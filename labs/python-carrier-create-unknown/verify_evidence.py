"""Independent requests against a synthetic loopback carrier and a persistent SQLite file."""
from collections import Counter
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from verify import (accept, create_schema, drain, read_intent, reconcile, recovery_status,
                    stage_receipt, start)


def receipt(ref, parent):
    return {"success": True, "msgData": {"orderId": ref, "waybillNoInfoList": [
        {"waybillType": 1, "waybillNo": parent},
        {"waybillType": 2, "waybillNo": "child-" + ref},
    ]}}


@contextmanager
def carrier():
    calls = Counter()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            ref = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["orderId"]
            calls[ref, self.path] += 1
            body = receipt(ref, "A-" + ref)
            data = json.dumps({"apiResultCode": "A1000", "apiResultData": json.dumps(body)}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls
        finally:
            server.shutdown()
            thread.join()


def initialize(db, base):
    with closing(sqlite3.connect(db)) as conn, conn:
        assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        create_schema(conn)
        conn.executemany("INSERT INTO intent VALUES (?, 'sale', ?, 'READY', NULL)",
                         [(name, i) for i, name in enumerate(("one", "two"), 1)])
    for ref in ("one", "two"):
        assert start(db, base, ref) == "FOUND"
    return read_intent(db, "one")[1]


def write(db, sql, *params):
    with closing(sqlite3.connect(db)) as conn, conn:
        assert conn.execute(sql, params).rowcount == 1


def replace_intent(db, state, snapshot):
    write(db, "UPDATE intent SET state=?, waybills=? WHERE ref='one'", state, snapshot)


def outcomes(db):
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute("SELECT incoming, outcome FROM receipt_inbox "
                            "WHERE ref='one' ORDER BY seq").fetchall()


def verify(db, base, calls):
    original = initialize(db, base)
    a = receipt("one", "A-one")
    b = receipt("one", "B-one")
    created = "WAYBILL_CREATED"
    assert outcomes(db) == [(original, "MATCH")]

    def hold():
        assert recovery_status(db, "one") == "REVIEW_REQUIRED"
        assert reconcile(db, base, "one") == "REVIEW_REQUIRED"
        assert start(db, base, "one") == "NO_CREATE"
        assert reconcile(db, base, "two") == "FOUND"
        assert calls == {("one", "/create"): 1, ("two", "/create"): 1}

    for broken in (original.replace("A-one", "B-one"), None, "{", "{}",
                   '{"parent":["B-one"],' + original[1:]):
        replace_intent(db, created, broken)
        hold()
        assert not accept(db, "one", a)  # An old MATCH is no permission to reuse B.
        assert read_intent(db, "one") == (created, broken)
        assert outcomes(db) == [(original, "MATCH")]
    replace_intent(db, created, original)
    assert reconcile(db, base, "one") == "FOUND"
    print("PASS changed/missing/broken snapshot -> REVIEW_REQUIRED; restore A -> FOUND")

    # WAL readers still see the last commit. The send path must recheck under its write lock.
    with closing(sqlite3.connect(db)) as writer, writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE intent SET state='READY', waybills=NULL WHERE ref='one'")
        assert recovery_status(db, "one") == "FOUND"
    hold()
    assert read_intent(db, "one") == ("READY", None)
    assert not accept(db, "one", a)
    print("PASS READY rollback with prior MATCH -> NO_CREATE; 1 create, 0 queries per leg")

    replace_intent(db, "UNKNOWN", None)
    hold()
    assert not accept(db, "one", b)
    assert not drain(db, "one", stage_receipt(db, "one", b))
    pending = outcomes(db)
    assert [result for _, result in pending] == ["MATCH", None]
    assert read_intent(db, "one") == ("UNKNOWN", None)
    hold()
    # Inject a second MATCH as an older writer could have done.
    replace_intent(db, created, original)
    write(db, "UPDATE receipt_inbox SET outcome='MATCH' WHERE ref='one' AND outcome IS NULL")
    hold()
    write(db, "UPDATE receipt_inbox SET outcome=NULL WHERE ref='one' AND incoming=?", pending[1][0])
    assert recovery_status(db, "one") == "PENDING_RECEIPT"
    assert reconcile(db, base, "one") == "REVIEW_REQUIRED"
    assert outcomes(db) == [(original, "MATCH"), (pending[1][0], "CONFLICT")]
    assert read_intent(db, "one") == (created, original)
    assert accept(db, "one", a)  # A matches. The whole ticket remains blocked.
    hold()
    write(db, "DELETE FROM receipt_conflict WHERE ref='one'")
    hold()
    print("PASS UNKNOWN rollback -> B pending; two MATCH rows held; restore A -> MATCH + CONFLICT")

    # No automatic reconstruction from an intent alone. Simulate an independently recovered receipt.
    write(db, "DELETE FROM receipt_inbox WHERE ref='two'")
    assert reconcile(db, base, "two") == "REVIEW_REQUIRED"
    assert accept(db, "two", receipt("two", "A-two"))
    assert reconcile(db, base, "two") == "FOUND"
    hold()
    print("PASS missing MATCH held; matching receipt restores leg two only; no extra HTTP")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions; disable Python optimization")
    with TemporaryDirectory(prefix="carrier-audit-") as folder, carrier() as (base, calls):
        verify(Path(folder) / "local.sqlite", base, calls)
    assert not Path(folder).exists()
