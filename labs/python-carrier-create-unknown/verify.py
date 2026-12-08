#!/usr/bin/env python3
"""Real loopback HTTP and SQLite; synthetic carrier, no outside endpoint."""
from collections import Counter
from contextlib import closing
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import ProxyHandler, Request, build_opener


def read_intent(db, ref):
    with closing(sqlite3.connect(db)) as store:
        return store.execute("SELECT state, waybills FROM intent WHERE ref=?", (ref,)).fetchone()


def post(base, path, ref):
    call = Request(base + path, json.dumps({"orderId": ref}).encode(),
                   {"Content-Type": "application/json"}, method="POST")
    try:
        # Neither proxy routing nor a real carrier belongs in this local lab.
        with build_opener(ProxyHandler({})).open(call, timeout=2) as response:
            outer = json.load(response)
        if isinstance(outer, dict) and outer.get("apiResultCode") == "A1000":
            inner = json.loads(outer.get("apiResultData", "null"))
            return inner if isinstance(inner, dict) else {}
    except (HTTPException, OSError, ValueError, TypeError):
        pass
    return {}


def accept(db, ref, body):
    if body.get("success") is not True:
        return False
    data = body.get("msgData")
    if not isinstance(data, dict) or data.get("orderId") != ref:
        return False
    bills = data.get("waybillNoInfoList")
    if not isinstance(bills, list):
        return False
    grouped = {"parent": [], "child": [], "return": []}
    kinds = {"1": "parent", "2": "child", "3": "return"}
    seen = set()
    for item in bills:
        if not isinstance(item, dict):
            return False
        kind, no = item.get("waybillType"), item.get("waybillNo")
        # The referenced spec uses strings in its table and integers in examples.
        if type(kind) not in (int, str) or str(kind) not in kinds:
            return False
        if not isinstance(no, str) or not no.strip() or no in seen:
            return False
        seen.add(no)
        grouped[kinds[str(kind)]].append(no)
    if len(grouped["parent"]) != 1:
        return False
    with closing(sqlite3.connect(db)) as store, store:
        store.execute("""
            UPDATE intent SET state='WAYBILL_CREATED', waybills=?
            WHERE ref=? AND state='UNKNOWN'
        """, (json.dumps(grouped, sort_keys=True), ref))
        return store.execute("SELECT state FROM intent WHERE ref=?", (ref,)).fetchone() == ("WAYBILL_CREATED",)


def start(db, base, ref):
    with closing(sqlite3.connect(db)) as store, store:
        # Commit a stable intent and mark uncertainty BEFORE the first network call.
        sent = store.execute("UPDATE intent SET state='UNKNOWN' WHERE ref=? AND state='READY'",
                             (ref,)).rowcount
    if sent != 1:
        return "NO_CREATE"
    body = post(base, "/create", ref)
    if body.get("success") is False and body.get("errorCode") == "8016":
        return "QUERY_REQUIRED"
    return "FOUND" if accept(db, ref, body) else "UNKNOWN"


def reconcile(db, base, ref, attempts=2):
    if read_intent(db, ref)[0] == "WAYBILL_CREATED":
        return "FOUND"
    if read_intent(db, ref)[0] != "UNKNOWN":
        return "NOT_STARTED"
    for _ in range(attempts):
        if accept(db, ref, post(base, "/query", ref)):
            return "FOUND"
    return "UNKNOWN"


def verify(db):
    with closing(sqlite3.connect(db)) as store, store:
        store.execute("""
            CREATE TABLE intent (
                ref TEXT PRIMARY KEY, sale TEXT NOT NULL, leg INTEGER NOT NULL,
                state TEXT NOT NULL, waybills TEXT, UNIQUE(sale, leg)
            ) STRICT
        """)
        store.executemany("INSERT INTO intent VALUES (?, 'sale-demo', ?, 'READY', NULL)",
                          [("leg-1", 1), ("leg-2", 2)])

    remote = {"leg-2"}  # An already-created independent leg for the duplicate test.
    calls = Counter()

    def response(ref):
        return {"success": True, "msgData": {"orderId": ref, "waybillNoInfoList": [
            {"waybillType": 2, "waybillNo": ref + "-child"},
            {"waybillType": "3", "waybillNo": ref + "-return"},
            {"waybillType": 1, "waybillNo": ref + "-parent"},
        ]}}

    class Carrier(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            ref = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["orderId"]
            key = (self.path, ref)
            calls[key] += 1
            if self.path == "/create" and ref not in remote:
                remote.add(ref)  # The carrier commits BEFORE the connection drops.
                self.connection.shutdown(socket.SHUT_WR)
                self.close_connection = True
                return
            if self.path == "/create":
                body = {"success": False, "errorCode": "8016", "msgData": None}
            elif ref == "leg-1" and calls[key] <= 2:
                if calls[key] == 2:
                    self.send_error(503)
                    return
                body = {"success": True, "msgData": None}
            else:
                body = response(ref) if ref in remote else {"success": True, "msgData": None}
            data = json.dumps({"apiResultCode": "A1000", "apiResultData": json.dumps(body)}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Carrier) as server:
        t = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            assert start(db, base, "leg-1") == "UNKNOWN"
            assert read_intent(db, "leg-1") == ("UNKNOWN", None)
            assert "leg-1" in remote

            # The next worker uses new SQLite connections to read the same intent.
            assert start(db, base, "leg-1") == "NO_CREATE"
            assert reconcile(db, base, "leg-1") == "UNKNOWN"  # Empty, then 503.
            assert read_intent(db, "leg-1") == ("UNKNOWN", None)
            assert calls[("/query", "leg-1")] == 2
            assert not accept(db, "leg-1", response("leg-2"))  # Wrong reference.
            incomplete = response("leg-1")
            incomplete["msgData"]["waybillNoInfoList"].pop()  # No parent.
            assert not accept(db, "leg-1", incomplete)
            assert read_intent(db, "leg-1") == ("UNKNOWN", None)
            assert reconcile(db, base, "leg-1") == "FOUND"
            assert reconcile(db, base, "leg-1") == "FOUND"  # Replay; no new calls.
            assert start(db, base, "leg-2") == "QUERY_REQUIRED"  # HTTP 200 / A1000 / 8016.
            assert read_intent(db, "leg-2") == ("UNKNOWN", None)
            assert reconcile(db, base, "leg-2") == "FOUND"
            for ref in sorted(remote):
                state, raw = read_intent(db, ref)
                assert state == "WAYBILL_CREATED"
                assert json.loads(raw) == {kind: [ref + "-" + kind] for kind in ("parent", "child", "return")}
            assert remote == {"leg-1", "leg-2"}
            assert calls == {("/create", "leg-1"): 1, ("/query", "leg-1"): 3,
                             ("/create", "leg-2"): 1, ("/query", "leg-2"): 1}
        finally:
            server.shutdown()
            t.join(timeout=2)
    assert not t.is_alive()
    assert server.socket.fileno() == -1
    print(f"SQLite {sqlite3.sqlite_version}: committed-but-lost=1 create/3 queries; "
          "empty+503=UNKNOWN; 8016=1 create/1 query; "
          "wrong ref/no parent rejected; 2 legs, typed waybills, socket closed")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="carrier-unknown-") as folder:
        verify(Path(folder) / "local.sqlite")
    assert not Path(folder).exists()
