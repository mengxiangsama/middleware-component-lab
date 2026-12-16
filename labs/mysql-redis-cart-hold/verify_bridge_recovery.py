"""Orders check inventory over HTTPS. A separate inventory worker queries decisions over HTTPS."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pymysql

from bridge import Fence, apply_verdict, lookup, now, prepare, read_fence, sweep
from inventory_https import ServiceAccessError, decide_via_service
from order_https import fetch_decision, recover_page, verdict_handler
from verify import execute
from verify_bridge_mtls import contexts, inventory_server, service_server


def exercise_recovery(a, b, inventory, orders):
    stock_db = a | {"database": "boundary_lab"}
    order_db = b | {"database": "boundary_lab"}
    lookups = []

    def read_order(operation):
        lookups.append(operation)
        with closing(pymysql.connect(**order_db)) as reader:
            return lookup(reader, operation)

    def quantities():
        return execute(inventory, "SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state")

    def booked():
        return execute(orders, "SELECT op,qty FROM booked_order ORDER BY op")

    # Each service has its own trust root, even though both endpoints use the loopback IP.
    with TemporaryDirectory(prefix="cart-identity-") as directory:
        stock, order_client, _, _ = contexts(Path(directory))
    with TemporaryDirectory(prefix="cart-identity-") as directory:
        decisions, worker, report, _ = contexts(Path(directory), "orders", "inventory")

    late = Fence(10, b"late", 7, 1)
    sale = Fence(20, b"sale", 7, 3)
    void = Fence(30, b"void", 8, 2)
    expiry = now(inventory) + 120000
    for f in (late, sale, void):
        execute(inventory, "INSERT INTO reserved VALUES(%s,%s,%s,%s,'CART',NULL)",
                (f.hold_id, f.member, f.qty, expiry))
        assert prepare(inventory, f) == "PREPARED"

    with inventory_server(stock, lambda hold_id: read_fence(stock_db, hold_id)) as source:
        # Commit two decisions but skip immediate reconciliation. No decision exists for hold 10.
        assert decide_via_service(orders, sale, "COMMIT", source.server_port, order_client) == "COMMIT"
        assert decide_via_service(orders, void, "ABORT", source.server_port, order_client) == "ABORT"
        assert source.statuses == [200, 200] and booked() == ((b"sale", 3),)
        execute(inventory, "UPDATE reserved SET expires_ms=0")
        for f in (late, sale, void):
            assert not sweep(inventory, f.hold_id)

        with closing(pymysql.connect(**stock_db)) as scan:
            with service_server(decisions, verdict_handler(read_order)) as api:
                port = api.server_port
                try:
                    recover_page(scan, port, report, limit=1)
                except ServiceAccessError:
                    assert api.statuses == [403] and not lookups
                else:
                    raise AssertionError("expected an explicit access error")
                execute(orders, "RENAME TABLE verdict TO unavailable")
                try:
                    assert recover_page(scan, port, worker, after=10, limit=1) == [(20, "WAIT")]
                    assert api.statuses[-1] == 503 and lookups == [sale.operation]
                finally:
                    execute(orders, "RENAME TABLE unavailable TO verdict")
            assert recover_page(scan, port, worker) == [(10, "WAIT"), (20, "WAIT"), (30, "WAIT")]
            assert quantities() == (("FENCED", 6),)
            print("report 403: no order lookup; SQL 503 and stopped service: WAIT, FENCED 6")

        with service_server(decisions, verdict_handler(read_order)) as resumed:
            port = resumed.server_port
            with closing(pymysql.connect(**stock_db)) as scan:
                stale = sale._replace(qty=2)
                result = fetch_decision(port, worker, stale)
                assert apply_verdict(scan, stale, result) == "CONFLICT"
                assert quantities() == (("FENCED", 6),)
                first = recover_page(scan, port, worker, limit=2)
                assert first == [(10, "WAIT"), (20, "ORDER")]
                assert resumed.statuses[-2:] == [404, 200]
                assert quantities() == (("FENCED", 3), ("ORDER", 3))
                # Settling hold 20 shrank the pending set. OFFSET would now jump over hold 30.
                assert execute(scan, """
                    SELECT hold_id FROM reserved WHERE state='FENCED' ORDER BY hold_id LIMIT 2 OFFSET 2
                """) == ()
                second = recover_page(scan, port, worker, after=first[-1][0], limit=2)
                assert second == [(30, "FREE")]
                assert quantities() == (("FENCED", 1), ("ORDER", 3), ("FREE", 2))
                assert recover_page(scan, port, worker, after=second[-1][0]) == []
                print("mismatch: CONFLICT; page 1: 10 WAIT, 20 ORDER; OFFSET 2 empty, after 20: 30 FREE")
                print("first pass: FENCED 1 / ORDER 3 / FREE 2")

            # A new pass starts at zero. The preceding pass did not permanently skip the first hold.
            with closing(pymysql.connect(**stock_db)) as restarted:
                assert recover_page(restarted, port, worker) == [(10, "WAIT")]
                assert quantities() == (("FENCED", 1), ("ORDER", 3), ("FREE", 2))
            assert decide_via_service(orders, late, "ABORT", source.server_port, order_client) == "ABORT"
            assert source.statuses == [200, 200, 200]
            with closing(pymysql.connect(**stock_db)) as scan:
                assert recover_page(scan, port, worker, limit=2) == [(10, "FREE")]
                assert recover_page(scan, port, worker) == []
                for f, expected in ((sale, "ORDER"), (void, "FREE"), (late, "FREE")):
                    assert apply_verdict(scan, f, fetch_decision(port, worker, f)) == expected

    assert execute(orders, "SELECT COUNT(*) FROM verdict") == ((3,),)
    assert booked() == ((b"sale", 3),) and quantities() == (("ORDER", 3), ("FREE", 3))
    print("new pass: 10 FREE; repeat scan empty; replay: verdicts 3, orders 1, ORDER 3 / FREE 3")
