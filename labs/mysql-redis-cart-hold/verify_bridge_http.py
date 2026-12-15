"""Fault injection fixture; deliberately no general network listener or auth demo."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from socket import SHUT_RDWR
from threading import Thread
import time

import pymysql

from bridge import Fence, decide, lookup, now, prepare, sweep
from bridge_http import query, reconcile
from verify import execute


def exercise_http(a, b, inventory, orders):
    expiry = now(inventory) + 1250
    execute(inventory, "INSERT INTO reserved VALUES (1,7,3,%s,'CART',NULL),"
                       "(2,7,2,%s,'CART',NULL),(3,8,1,%s,'CART',NULL)", (expiry, expiry, expiry))
    commit, abort = Fence(1,b"commit",7,3), Fence(2,b"abort",7,2)
    for fence in (commit, abort):
        assert prepare(inventory, fence) == "PREPARED"
    faults = {"before": {commit.operation}, "after": {commit.operation, abort.operation}, "read": set()}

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
            args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fence = Fence(args["hold_id"], op, args["member"], args["qty"])
            if op in faults["before"]:
                faults["before"].remove(op)
                self.disconnect()
                return
            with closing(pymysql.connect(**(b | {"database": "boundary_lab"}))) as db:
                result = decide(db, fence, args["decision"])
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
                assert query(port, "POST", commit, "ABORT")[-1] == "COMMIT"
                assert query(port, "POST", abort, "COMMIT")[-1] == "ABORT"
                for _ in range(2):
                    assert reconcile(resumed, port, commit) == "ORDER"
                    assert reconcile(resumed, port, abort) == "FREE"
            assert execute(orders, "SELECT op,qty FROM booked_order") == ((commit.operation,3),)
            assert execute(inventory, "SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state") == (
                ("ORDER", 3), ("FREE", 3))
        finally:
            server.shutdown()
            worker.join()
    print("two real MySQL instances + loopback HTTP: POST reply absent both before decision and after COMMIT/ABORT")
    print("expired unresolved and truncated GET remain fenced; original verified decision converges to ORDER 3 / FREE 3 once")
