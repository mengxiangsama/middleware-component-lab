"""Actual MySQL + loopback HTTP; the carrier contract and every identifier are synthetic."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
from threading import Thread

import pymysql

from lifecycle import transition
from verify import execute as sql, tx


def intent(connection, scope):
    return sql(connection, """SELECT p.phase,h.carrier_ref,h.expected_qty,h.waybill
         FROM mall_parcel p JOIN handoff_intent h USING(tenant_id,order_id,parcel_id)
         WHERE p.tenant_id=%s AND p.order_id=%s AND p.parcel_id=%s""", scope)


def valid(reply, scope, ref, qty):
    return (isinstance(reply, dict) and reply.get("ref") == ref
            and reply.get("status") == "CREATED"
            and type(reply.get("parcel")) is int and reply["parcel"] == scope[2]
            and type(reply.get("qty")) is int and reply["qty"] == qty
            and isinstance(reply.get("waybill"), str)
            and re.fullmatch(r"[A-Z0-9-]{1,64}", reply["waybill"]) is not None)


def accept(connection, scope, reply):
    # The parent lock order is the same as cancel and begin; recheck after the network call.
    with tx(connection):
        seen = sql(connection, """SELECT phase FROM mall_parcel
                                  WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", scope)
        found = intent(connection, scope) if seen else ()
        if not found:
            return False
        phase, ref, qty, label = found[0]
        if not valid(reply, scope, ref.decode("ascii"), qty):
            return False
        candidate = reply["waybill"].encode("ascii")
        if phase == "WAYBILL_CREATED":
            return label == candidate
        if phase != "HANDOFF_PENDING" or label is not None:
            return False
        sql(connection, """UPDATE handoff_intent SET waybill=%s
                 WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s""", (candidate, *scope))
        sql(connection, """UPDATE mall_parcel SET phase='WAYBILL_CREATED'
                 WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s""", scope)
    return True


def wire(port, method, path, payload=None):
    with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as client:
        client.request(method, path, body=None if payload is None else json.dumps(payload),
                       headers={"Content-Type": "application/json"})
        with client.getresponse() as response:
            data = response.read(4097)
            if response.status != 200 or len(data) > 4096:
                return None
            try:
                return json.loads(data)
            except (ValueError, UnicodeError):
                return None


def recover(connection, scope, port):
    found = intent(connection, scope)
    if not found:
        return "NOT_FOUND"
    phase, ref, _, label = found[0]
    if phase == "WAYBILL_CREATED":
        return label
    if phase != "HANDOFF_PENDING":
        return phase
    try:
        reply = wire(port, "GET", "/waybill/" + ref.decode("ascii"))
    except (OSError, HTTPException):
        return "HANDOFF_PENDING"
    if not accept(connection, scope, reply):
        return "HANDOFF_PENDING"
    return intent(connection, scope)[0][3]


def check_handoff_http(cfg, a, observer):
    scope = (1,100,103)  # Active replacement parcel with two committed line assignments.
    attempts = {"created": [], "queried": [], "records": {}}

    class Carrier(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def respond(self, status, payload):
            encoded = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            attempts["created"].append((self.path, payload))
            attempts["records"][payload["ref"]] = dict(payload, status="CREATED", waybill="SAMPLE-001")
            self.close_connection = True  # The synthetic carrier applied the request before transport failure.

        def do_GET(self):
            ref = self.path.rsplit("/", 1)[-1]
            attempts["queried"].append(self.path)
            record = attempts["records"].get(ref)
            count = attempts["queried"].count(self.path)
            if record is None or count == 1:
                self.respond(404, {})
            elif count == 2:
                self.respond(200, dict(record, qty=record["qty"] - 1))
            else:
                self.respond(200, record)

    balances = """SELECT line_id,allocated FROM mall_line
                  WHERE tenant_id=1 AND order_id=100 ORDER BY line_id"""
    with HTTPServer(("127.0.0.1", 0), Carrier) as server:
        bg = Thread(target=server.serve_forever, daemon=True)
        bg.start()
        try:
            port = server.server_port
            assert transition(a, scope, "begin_handoff", carrier_ref="pack-103-a") == "HANDOFF_STARTED"
            assert intent(observer, scope) == (("HANDOFF_PENDING", b"pack-103-a", 2, None),)
            assert intent(observer, (1,100,102)) == ()
            try:
                wire(port, "POST", "/waybill", {"ref":"pack-103-a", "parcel":103, "qty":2})
            except RemoteDisconnected:
                pass
            else:
                raise AssertionError("POST response was not interrupted")

            with closing(pymysql.connect(**cfg)) as replacement:
                assert transition(replacement, scope, "begin_handoff",
                                  carrier_ref="should-not-replace") == "HANDOFF_PENDING"
                assert recover(replacement, (2,100,103), port) == "NOT_FOUND"
                for _ in range(2):
                    assert recover(replacement, scope, port) == "HANDOFF_PENDING"
                    assert transition(replacement, scope, "cancel") == "HANDOFF_PENDING"
                    assert intent(observer, scope) == (("HANDOFF_PENDING",b"pack-103-a",2,None),)
                    assert sql(observer, balances) == ((11,2),(12,1))
                assert recover(replacement, scope, port) == b"SAMPLE-001"
                assert recover(replacement, scope, port) == b"SAMPLE-001"  # no second network lookup
                assert accept(replacement, scope, attempts["records"]["pack-103-a"])
                assert not accept(replacement, scope, dict(attempts["records"]["pack-103-a"], waybill="OTHER"))
                assert transition(replacement, scope, "cancel") == "WAYBILL_CREATED"
            assert attempts["created"] == [("/waybill", {"ref":"pack-103-a","parcel":103,"qty":2})]
            assert attempts["queried"] == ["/waybill/pack-103-a"] * 3
            assert intent(observer, scope) == (("WAYBILL_CREATED",b"pack-103-a",2,b"SAMPLE-001"),)
            assert sql(observer, balances) == ((11,2),(12,1))
        finally:
            server.shutdown()
            bg.join(timeout=3)
    print("MySQL + HTTP: POST reply lost; original reference queried 3 times (404, wrong qty, exact)")
    print("one create only; two parcel pieces stay reserved; exact waybill replay accepted, conflict rejected")
