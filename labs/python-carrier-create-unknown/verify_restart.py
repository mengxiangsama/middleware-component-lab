#!/usr/bin/env python3
"""Real child-process SIGKILL and a persistent SQLite intent; no real carrier."""
from collections import Counter
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.parse import urlsplit

from verify import mark_unknown, read_intent, reconcile, start


def worker(action, db, base, ref):
    # Only permit the fixture's local HTTP endpoint for these worker modes.
    url = urlsplit(base)
    if (url.scheme != "http" or not url.port or url.netloc != f"127.0.0.1:{url.port}"
            or url.path or url.query or url.fragment):
        raise ValueError("worker only accepts the isolated loopback endpoint")
    if action == "before-send":
        assert mark_unknown(db, ref)
        # A precise process fault boundary, after the SQLite commit but before send.
        print("ready-to-send", flush=True)
        Event().wait(15)  # Parent will stop this process; never issue a request in this mode.
        raise RuntimeError("parent did not stop fixture in time")
    if action == "create":
        print(start(db, base, ref), flush=True)
    elif action == "recover":
        assert start(db, base, ref) == "NO_CREATE"  # Recovery path cannot issue create.
        print(reconcile(db, base, ref, attempts=1), flush=True)
    else:
        raise ValueError(action)


@contextmanager
def owning_worker(action, db, base, ref):
    cmd = [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", action, str(db), base, ref]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)


def run_recovery(db, base, ref):
    with owning_worker("recover", db, base, ref) as child:
        out, err = child.communicate(timeout=6)
        assert child.returncode == 0, (out, err)
        return out.strip()


def force_stop(child):
    assert child.poll() is None
    child.kill()   # On Linux this sends SIGKILL only to this owned child.
    _, err = child.communicate(timeout=4)
    assert child.returncode == -9, (child.returncode, err)


def verify_restart(db):
    after_ref, before_ref = "committed-leg", "not-yet-sent-leg"
    with closing(sqlite3.connect(db)) as store, store:
        assert store.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        store.executescript("""
            CREATE TABLE intent (
                ref TEXT PRIMARY KEY, sale TEXT NOT NULL, leg INTEGER NOT NULL,
                state TEXT NOT NULL, waybills TEXT, UNIQUE(sale, leg)
            ) STRICT;
        """)
        store.executemany("INSERT INTO intent VALUES (?, 'sale-demo', ?, 'READY', NULL)",
                          [(after_ref, 1), (before_ref, 2)])
    committed = Event()
    allow_response = Event()
    remote = set()  # Independent synthetic carrier keeps state while workers die.
    calls = Counter()

    class Carrier(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            ref = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["orderId"]
            key = (self.path, ref)
            calls[key] += 1
            if self.path == "/create":
                if ref != after_ref or ref in remote:
                    self.send_error(409)
                    return
                remote.add(ref)
                committed.set()
                # Neither an HTTP success nor an error is returned to the alive
                # child: the parent kills that child while this reply is blocked.
                allow_response.wait(5)
                self.close_connection = True
                return
            if self.path != "/query":
                self.send_error(404)
                return
            if ref in remote and calls[key] > 1:
                data = {"orderId": ref, "waybillNoInfoList": [
                    {"waybillType": 2, "waybillNo": ref + "-child"},
                    {"waybillType": 1, "waybillNo": ref + "-parent"},
                ]}
            else:
                data = None  # Empty may indicate delayed visibility or no request.
            body = {"apiResultCode": "A1000", "apiResultData": json.dumps({"success": True, "msgData": data})}
            payload = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with HTTPServer(("127.0.0.1", 0), Carrier) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        serving = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.03})
        serving.start()
        try:
            with owning_worker("create", db, base, after_ref) as child:
                assert committed.wait(4), "the fixture carrier did not apply the request"
                assert read_intent(db, after_ref) == ("UNKNOWN", None)
                force_stop(child)
            allow_response.set()
            assert run_recovery(db, base, after_ref) == "UNKNOWN"
            assert read_intent(db, after_ref) == ("UNKNOWN", None)
            assert run_recovery(db, base, after_ref) == "FOUND"
            state, stored = read_intent(db, after_ref)
            assert state == "WAYBILL_CREATED"
            assert json.loads(stored) == {"parent": [after_ref+"-parent"],
                                          "child": [after_ref+"-child"], "return": []}
            assert run_recovery(db, base, after_ref) == "FOUND"
            assert read_intent(db, after_ref) == (state, stored)

            with owning_worker("before-send", db, base, before_ref) as child:
                assert select.select([child.stdout], [], [], 4)[0], "child did not reach send boundary"
                assert child.stdout.readline().strip() == "ready-to-send"
                assert read_intent(db, before_ref) == ("UNKNOWN", None)
                force_stop(child)
            assert run_recovery(db, base, before_ref) == "UNKNOWN"
            assert read_intent(db, before_ref) == ("UNKNOWN", None)
        finally:
            allow_response.set()
            server.shutdown()
            serving.join(timeout=4)
    assert not serving.is_alive() and server.socket.fileno() == -1
    assert calls == {("/create", after_ref): 1, ("/query", after_ref): 2,
                     ("/query", before_ref): 1}, calls
    assert remote == {after_ref}
    print(f"SQLite {sqlite3.sqlite_version}/WAL: carrier applied then SIGKILL -> 1 create, 2 queries; early empty stayed UNKNOWN, later recovered original parent/child")
    print("SIGKILL between local commit and first send -> 0 creates, 1 query, still UNKNOWN; no new reference")


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "--worker":
        worker(*sys.argv[2:])
    elif len(sys.argv) == 1:
        if sys.platform != "linux":
            raise SystemExit("this fixture expects Linux SIGKILL and pipe select")
        with TemporaryDirectory(prefix="carrier-worker-restart-") as tmp:
            verify_restart(Path(tmp) / "intents.db")
    else:
        raise SystemExit("use verify_restart.py locally (no arguments)")
