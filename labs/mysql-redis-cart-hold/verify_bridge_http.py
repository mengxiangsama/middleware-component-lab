"""Fault injection fixture; deliberately no general network listener or auth demo."""
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from socket import SHUT_RDWR
from threading import Thread
import time

import pymysql

from bridge import Fence, decide_prepared, lookup, now, prepare, sweep
from bridge_http import decode_verdict, query, reconcile
from verify import execute


def check_preparation(port, inventory, orders, commit, abort):
    def rejected(f, decision, expected):
        with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as client:
            body = json.dumps(dict(hold_id=f.hold_id, member=f.member, qty=f.qty, decision=decision))
            client.request("POST", "/verdict/" + f.operation.hex(), body=body,
                           headers={"Content-Type": "application/json"})
            status = client.getresponse().status
        counts = execute(orders, "SELECT (SELECT COUNT(*) FROM verdict), COUNT(*) FROM booked_order")
        assert (status, counts) == (expected, ((0, 0),)), (status, counts)

    early = Fence(3, b"early", 8, 1)
    inventory.begin()
    try:
        execute(inventory, "UPDATE reserved SET state='FENCED',op=%s WHERE hold_id=3", (early.operation,))
        assert execute(inventory, "SELECT state,op FROM reserved WHERE hold_id=3") == (("FENCED", b"early"),)
        rejected(early, "COMMIT", 503)
    finally:
        inventory.rollback()
    assert execute(inventory, "SELECT state,op FROM reserved WHERE hold_id=3") == (("CART", None),)
    rejected(early, "ABORT", 503)
    rejected(early._replace(hold_id=99), "COMMIT", 503)
    for other in (abort._replace(hold_id=commit.hold_id), abort._replace(operation=b"other"),
                  abort._replace(member=8), abort._replace(qty=3)):
        rejected(other, "COMMIT", 409)
    rejected(abort._replace(qty=3), "ABORT", 409)

    # Make the actual inventory read fail. No terminal decision may be inferred.
    execute(inventory, "RENAME TABLE reserved TO unavailable")
    try:
        rejected(abort, "ABORT", 503)
    finally:
        execute(inventory, "RENAME TABLE unavailable TO reserved")
    assert execute(inventory, "SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state") == (
        ("CART", 1), ("FENCED", 5))
    print("uncommitted / rolled back / absent / SQL failure: 503; mismatched receipt: 409; verdicts 0, orders 0")


def exercise_http(a, b, inventory, orders):
    expiry = now(inventory) + 1250
    execute(inventory, "INSERT INTO reserved VALUES (1,7,3,%s,'CART',NULL),"
                       "(2,7,2,%s,'CART',NULL),(3,8,1,%s,'CART',NULL)", (expiry, expiry, expiry))
    commit, abort = Fence(1,b"commit",7,3), Fence(2,b"abort",7,2)
    for fence in (commit, abort):
        assert prepare(inventory, fence) == "PREPARED"
    faults = {"before": {commit.operation}, "after": {commit.operation, abort.operation}, "read": set()}
    extra_fields = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def disconnect(self):
            self.connection.shutdown(SHUT_RDWR)
            self.close_connection = True

        def write_verdict(self, op, row):
            if row is None:
                self.send_error(404)
                return
            hold, member, qty, decision = row
            payload = json.dumps(dict(operation=op.hex(), hold_id=hold,
                                      member=member, qty=qty, decision=decision)).encode()
            # Corrupt a real lookup before calculating Content-Length. No disconnect here.
            if self.command == "GET" and op in extra_fields:
                payload = payload[:-1] + b"," + extra_fields.pop(op) + b"}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if op in faults["read"]:
                faults["read"].remove(op)
                self.wfile.write(payload[:8])
                self.wfile.flush()
                self.disconnect()
            else:
                self.wfile.write(payload)

        def do_GET(self):
            op = bytes.fromhex(self.path.rsplit("/", 1)[1])
            with closing(pymysql.connect(**(b | {"database": "boundary_lab"}))) as db:
                self.write_verdict(op, lookup(db, op))

        def do_POST(self):
            op = bytes.fromhex(self.path.rsplit("/", 1)[1])
            try:
                args = decode_verdict(self.rfile.read(int(self.headers["Content-Length"])))
            except ValueError:
                self.send_error(400)
                return
            fence = Fence(args["hold_id"], op, args["member"], args["qty"])
            if op in faults["before"]:
                faults["before"].remove(op)
                self.disconnect()
                return
            with closing(pymysql.connect(**(b | {"database": "boundary_lab"}))) as db:
                try:
                    result = decide_prepared(db, a | {"database": "boundary_lab"}, fence, args["decision"])
                except pymysql.MySQLError:
                    # An unavailable database leaves the outcome unknown. Query by the same key.
                    self.send_error(503)
                    return
                if result == "WAIT":
                    self.send_error(503)
                    return
                if result == "CONFLICT":
                    self.send_error(409)
                    return
                if op in faults["after"]:
                    faults["after"].remove(op)
                    self.disconnect()
                    return
                self.write_verdict(op, lookup(db, op))

    def state(db, hold):
        return execute(db, "SELECT state FROM reserved WHERE hold_id=%s", (hold,))[0][0]

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            port = server.server_port
            with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as client:
                client.request("POST", "/verdict/" + commit.operation.hex(),
                               body=b'{"hold_id":1,"member":7,"qty":3,"decision":"COMMIT","decision":"ABORT"}',
                               headers={"Content-Type": "application/json"})
                assert client.getresponse().status == 400
            assert lookup(orders, commit.operation) is None
            assert execute(orders, "SELECT COUNT(*) FROM booked_order") == ((0,),)
            assert state(inventory, 1) == "FENCED"

            check_preparation(port, inventory, orders, commit, abort)
            assert query(port, "POST", commit, "COMMIT") is None
            assert lookup(orders, commit.operation) is None
            assert execute(orders, "SELECT COUNT(*) FROM booked_order") == ((0,),)
            until = time.monotonic() + 5
            while now(inventory) < expiry:
                assert time.monotonic() < until
                time.sleep(.02)
            assert not sweep(inventory, 1) and sweep(inventory, 3)
            assert reconcile(inventory, port, commit) == "WAIT"
            assert state(inventory, 1) == "FENCED"

            assert query(port, "POST", commit, "COMMIT") is None
            assert query(port, "POST", abort, "ABORT") is None
            assert lookup(orders, commit.operation)[-1] == "COMMIT"
            assert lookup(orders, abort.operation)[-1] == "ABORT"
            assert state(inventory, 1) == state(inventory, 2) == "FENCED"
            faults["read"].add(abort.operation)
            with closing(pymysql.connect(**(a | {"database": "boundary_lab"}))) as resumed:
                assert reconcile(resumed, port, abort) == "WAIT"
                assert state(resumed, 2) == "FENCED"
                assert reconcile(resumed, port, Fence(1, commit.operation, 7, 2)) == "CONFLICT"
                assert state(resumed, 1) == "FENCED"

                def ambiguous(fence, field):
                    extra_fields[fence.operation] = field
                    outcome = reconcile(resumed, port, fence)
                    assert not extra_fields
                    return outcome

                # Exercise both directions before checking inventory against the order ledger.
                first = ambiguous(commit, b'"decision":"ABORT"')
                second = ambiguous(abort, b'"decision":"COMMIT"')
                states = (state(resumed, 1), state(resumed, 2))
                booked = execute(orders, "SELECT op,qty FROM booked_order")
                assert (first, second, states, booked) == (
                    "WAIT", "WAIT", ("FENCED", "FENCED"), ((commit.operation, 3),)
                ), (first, second, states, booked)
                for field in (br'"decisi\u006fn":"ABORT"', b'"decision":"COMMIT"',
                              b'"qty":3', b'"qty":2', b'"member":7', b'"hold_id":1',
                              b'"operation":"' + commit.operation.hex().encode() + b'"'):
                    assert ambiguous(commit, field) == "WAIT", field
                assert not sweep(resumed, 1) and not sweep(resumed, 2)
                assert execute(resumed, "SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state") == (
                    ("FENCED", 5), ("FREE", 1))

                # A second valid request with the same key is an ordinary retry.
                assert query(port, "POST", commit, "COMMIT") == (1, 7, 3, "COMMIT")
                assert query(port, "POST", abort, "ABORT") == (2, 7, 2, "ABORT")
                assert query(port, "POST", commit, "ABORT")[-1] == "COMMIT"
                assert query(port, "POST", abort, "COMMIT")[-1] == "ABORT"
                for _ in range(2):
                    assert reconcile(resumed, port, commit) == "ORDER"
                    assert reconcile(resumed, port, abort) == "FREE"
            # After settlement there is no longer a FENCED row. Return the original verdict.
            assert query(port, "POST", commit, "ABORT") == (1, 7, 3, "COMMIT")
            assert query(port, "POST", abort, "COMMIT") == (2, 7, 2, "ABORT")
            assert query(port, "POST", commit._replace(qty=2), "COMMIT") is None
            assert execute(orders, "SELECT COUNT(*) FROM verdict") == ((2,),)
            assert execute(orders, "SELECT op,qty FROM booked_order") == ((commit.operation,3),)
            assert execute(inventory, "SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state") == (
                ("ORDER", 3), ("FREE", 3))
        finally:
            server.shutdown()
            worker.join()
    print("terminal replay: COMMIT / ABORT unchanged; verdicts 2, orders 1, booked 3")
    print("two real MySQL instances + loopback HTTP: POST reply absent both before decision and after COMMIT/ABORT")
    print("duplicate field in POST: 400, no verdict or order; ambiguous GET: WAIT, FENCED 5 / FREE 1, booked 3")
    print("expired unresolved and truncated GET remain fenced; original verified decision converges to ORDER 3 / FREE 3 once")
