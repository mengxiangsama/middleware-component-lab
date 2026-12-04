"""Recover an unacknowledged stock event on an isolated Valkey."""
from contextlib import closing
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

STREAM, GROUP = "lab:stock:events", "projection"
FIELDS = ["event_id", "reserve-101", "units", "2"]


def run_case(root, server, cli):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])

    def call(*words, mode="--json"):
        return subprocess.run(
            [cli, "-2", "-e", mode, "-h", "127.0.0.1", "-p", port, *words],
            timeout=5, capture_output=True, text=True, check=True,
        ).stdout

    def cmd(*words):
        return json.loads(call(*words))

    with (root / "server.log").open("w+") as log:
        process = subprocess.Popen(
            [server, "--bind", "127.0.0.1", "--port", port, "--protected-mode",
             "yes", "--save", "", "--appendonly", "no", "--dir", str(root)],
            stdout=log, stderr=log,
        )
        try:
            deadline = monotonic() + 8
            while monotonic() < deadline:
                if process.poll() is not None:
                    log.seek(0)
                    raise AssertionError(log.read())
                try:
                    info = call("INFO", "server", mode="--raw")
                except subprocess.CalledProcessError:
                    sleep(.03)
                    continue
                if f"process_id:{process.pid}" not in info.splitlines():
                    raise AssertionError("another process owns the port")
                break
            else:
                raise AssertionError("isolated Valkey failed to start")
            verify_stock_events(root / "warehouse.db", cmd)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)


def apply(db, fields):
    event_id, change = fields[1], int(fields[3])
    with db:
        inserted = db.execute("INSERT INTO processed VALUES (?) ON CONFLICT DO NOTHING",
                              (event_id,)).rowcount
        if inserted:
            db.execute("UPDATE stock SET units = units - ?", (change,))
    return inserted


def verify_stock_events(path, cmd):
    assert cmd("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"
    msg_id = cmd("XADD", STREAM, "*", *FIELDS)
    assert cmd("XREADGROUP", "GROUP", GROUP, "A", "COUNT", "1", "STREAMS", STREAM, ">") == [
        [STREAM, [[msg_id, FIELDS]]]
    ]
    with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(path)) as reader:
        db.executescript("CREATE TABLE processed (event_id TEXT PRIMARY KEY NOT NULL);"
                         "CREATE TABLE stock (units INTEGER NOT NULL); INSERT INTO stock VALUES (7);")
        assert apply(db, FIELDS) == 1
        assert reader.execute("SELECT units FROM stock").fetchone() == (5,)
        assert cmd("XPENDING", STREAM, GROUP)[0] == 1
        # Simulate A leaving after DB commit, before ACK: do not ACK as A.
        assert cmd("XREADGROUP", "GROUP", GROUP, "B", "COUNT", "1", "STREAMS", STREAM, ">") is None
        assert cmd("XAUTOCLAIM", STREAM, GROUP, "B", "60000", "0-0", "COUNT", "10") == [
            "0-0", [], []
        ]
        # Set idle only for this lab to advance time without a minute of sleep.
        assert cmd("XCLAIM", STREAM, GROUP, "A", "0", msg_id, "IDLE", "120000", "JUSTID") == [
            msg_id
        ]
        cursor, claimed, deleted = cmd("XAUTOCLAIM", STREAM, GROUP, "B", "60000", "0-0",
                                       "COUNT", "10")
        assert cursor == "0-0" and claimed == [[msg_id, FIELDS]] and deleted == []
        pending = cmd("XPENDING", STREAM, GROUP, "-", "+", "10")
        assert len(pending) == 1 and pending[0][:2] == [msg_id, "B"] and pending[0][3] == 2
        assert apply(db, claimed[0][1]) == 0
        assert reader.execute("SELECT units FROM stock").fetchone() == (5,)
        assert reader.execute("SELECT event_id FROM processed").fetchall() == [("reserve-101",)]
        assert cmd("XACK", STREAM, GROUP, msg_id) == 1
        assert cmd("XPENDING", STREAM, GROUP)[0] == 0 and cmd("XLEN", STREAM) == 1
        print("pending A -> B; deliveries=2; SQLite stock 7 -> 5 -> 5; pending=0; stream=1")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify.py /path/to/valkey-server /path/to/valkey-cli")
    with TemporaryDirectory(prefix="valkey-stock-reclaim-") as directory:
        tmp = Path(directory)
        run_case(tmp, sys.argv[1], sys.argv[2])
    assert not tmp.exists()
