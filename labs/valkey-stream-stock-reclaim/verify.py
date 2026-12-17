"""Recover an unacknowledged stock event on an isolated Valkey."""
from contextlib import closing
from dataclasses import dataclass
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from reservation import GROUP, STREAM, handle, initialize, ticket


FIELDS = ["event_id", "reserve-101", "sku", "red", "units", "2"]


@dataclass(frozen=True)
class Command:
    cli: str
    port: str

    def call(self, *words, mode="--json"):
        return subprocess.run(
            [self.cli, "-2", "-e", mode, "-h", "127.0.0.1", "-p", self.port, *words],
            timeout=5, capture_output=True, text=True, check=True,
        ).stdout

    def __call__(self, *words):
        return json.loads(self.call(*words))


def run_case(root, server, cli, exercise):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    cmd = Command(cli, port)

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
                    info = cmd.call("INFO", "server", mode="--raw")
                except subprocess.CalledProcessError:
                    sleep(.03)
                    continue
                if f"process_id:{process.pid}" not in info.splitlines():
                    raise AssertionError("another process owns the port")
                break
            else:
                raise AssertionError("isolated Valkey failed to start")
            exercise(root / "warehouse.db", cmd)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)


def verify_stock_events(path, cmd):
    assert cmd("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"
    msg_id = cmd("XADD", STREAM, "*", *FIELDS)
    received = cmd("XREADGROUP", "GROUP", GROUP, "A", "COUNT", "1", "STREAMS", STREAM, ">")
    assert received == [[STREAM, [[msg_id, FIELDS]]]]
    initialize(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as reader:
        reader.execute("INSERT INTO stock VALUES ('red',7)")

        def interrupted():
            raise InterruptedError("simulate lost ACK")

        try:
            handle(cmd, path, ticket(cmd, "A", received[0][1][0]), after_commit=interrupted)
        except InterruptedError as exc:
            assert str(exc) == "simulate lost ACK"
        else:
            raise AssertionError("expected interruption")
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
        assert handle(cmd, path, ticket(cmd, "B", claimed[0])) == ("RESERVED", 1)
        assert reader.execute("SELECT units FROM stock").fetchone() == (5,)
        assert reader.execute("SELECT event_id FROM receipt").fetchall() == [("reserve-101",)]
        assert cmd("XPENDING", STREAM, GROUP)[0] == 0 and cmd("XLEN", STREAM) == 1
        print("pending A -> B; deliveries=2; SQLite stock 7 -> 5 -> 5; pending=0; stream=1")


if __name__ == "__main__":
    if len(sys.argv) != 3 or not __debug__:
        raise SystemExit("usage: verify.py /path/to/valkey-server /path/to/valkey-cli")
    with TemporaryDirectory(prefix="valkey-stock-reclaim-") as directory:
        tmp = Path(directory)
        run_case(tmp, sys.argv[1], sys.argv[2], verify_stock_events)
    assert not tmp.exists()
