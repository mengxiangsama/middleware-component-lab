"""Real Redis Streams plus a SQLite shipment projection; all data is synthetic."""
from contextlib import closing
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

GROUP = "dispatch"


def exercise(redis, root, safe):
    stream = "lab:shipment:" + ("handover" if safe else "removed-early")
    with closing(sqlite3.connect(root / (stream.rsplit(":", 1)[-1] + ".db"))) as db:
        db.executescript("""
            CREATE TABLE receipt(event TEXT PRIMARY KEY, qty INTEGER NOT NULL);
            CREATE TABLE projection(id INTEGER PRIMARY KEY, qty INTEGER NOT NULL);
            INSERT INTO projection VALUES(1,0);
        """)

        def read(consumer, limit):
            result = redis("XREADGROUP", "GROUP", GROUP, consumer, "COUNT", limit,
                           "STREAMS", stream, ">")
            return result[0][1] if result else []

        def apply(fields):
            row = dict(zip(fields[::2], fields[1::2], strict=True))
            event, qty = row["event"], int(row["qty"])
            with db:
                r = db.execute("SELECT qty FROM receipt WHERE event=?", (event,)).fetchone()
                if r:
                    assert r == (qty,), "same event with mismatched quantity"
                    return False
                db.execute("INSERT INTO receipt VALUES(?,?)", (event, qty))
                db.execute("UPDATE projection SET qty=qty+?", (qty,))
                return True

        assert redis("XGROUP", "CREATE", stream, GROUP, "0", "MKSTREAM") == "OK"
        ids = {e: redis("XADD", stream, "*", "event", e, "qty", qty)
               for e, qty in (("A", 10), ("B", 20), ("C", 30))}
        first = read("retired", 2)
        assert [entry[0] for entry in first] == [ids["A"], ids["B"]]
        assert apply(first[0][1]) is True  # A committed; neither message was acknowledged.
        assert len(redis("XPENDING", stream, GROUP, "-", "+", 10, "retired")) == 2

        cursor, claimed = "0-0", []
        if not safe:
            assert redis("XGROUP", "DELCONSUMER", stream, GROUP, "retired") == 2
        for _ in range(10):
            cursor, page, deleted = redis("XAUTOCLAIM", stream, GROUP, "replacement",
                                          0, cursor, "COUNT", 1)
            assert deleted == [], "nothing was trimmed in this test"
            claimed.extend(page)
            if cursor == "0-0":
                break
        else:
            raise AssertionError("claim sweep exceeded fixture budget")
        assert [item[0] for item in claimed] == ([ids["A"], ids["B"]] if safe else [])
        assert redis("XPENDING", stream, GROUP, "-", "+", 10, "retired") == []
        if safe:
            assert redis("XGROUP", "DELCONSUMER", stream, GROUP, "retired") == 0
            # The replacement's entries still belong to it after the removal.
            assert len(redis("XPENDING", stream, GROUP, "-", "+", 10, "replacement")) == 2
            for sid, fields in claimed:
                assert apply(fields) == (sid == ids["B"])
                assert redis("XACK", stream, GROUP, sid) == 1

        following = read("replacement", 3)
        assert [entry[0] for entry in following] == [ids["C"]]
        assert apply(following[0][1])
        assert redis("XACK", stream, GROUP, ids["C"]) == 1
        assert redis("XPENDING", stream, GROUP)[0] == 0
        assert [entry[0] for entry in redis("XRANGE", stream, "-", "+")] == list(ids.values())
        group_fields = redis("XINFO", "GROUPS", stream)[0]
        group = dict(zip(group_fields[::2], group_fields[1::2], strict=True))
        assert group["lag"] == 0
        receipts = db.execute("SELECT event FROM receipt ORDER BY event").fetchall()
        assert receipts == ([("A",), ("B",), ("C",)] if safe else [("A",), ("C",)])
        assert db.execute("SELECT qty FROM projection").fetchone() == ((60 if safe else 40),)
        if safe:
            print("claim before remove: moved 2, deleted consumer with 0 pending, A dedup, B recovered, projection=60")
        else:
            print("remove before claim: lost 2 pending refs, 3 bodies remain, lag=0/pending=0, B missing, projection=40")


def run(server, cli, root):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with (root / "redis.log").open("wb") as log:
        process = subprocess.Popen([server, "--bind", "127.0.0.1", "--port", str(port),
                                    "--save", "", "--appendonly", "no", "--dir", str(root)],
                                    stdout=log, stderr=subprocess.STDOUT)
        try:
            def redis(*args):
                r = subprocess.run([cli, "-h", "127.0.0.1", "-p", str(port), "-2", "--json",
                                    *map(str, args)], text=True, capture_output=True, timeout=4)
                if r.returncode or r.stderr:
                    raise RuntimeError(r.stderr or r.stdout)
                return json.loads(r.stdout)

            for _ in range(40):
                assert process.poll() is None, "lab Redis stopped"
                try:
                    assert redis("PING") == "PONG"
                    break
                except RuntimeError:
                    time.sleep(.05)
            else:
                raise RuntimeError("lab Redis did not start")
            assert process.poll() is None
            print(subprocess.check_output([server, "--version"], text=True).strip(),
                  "SQLite", sqlite3.sqlite_version)
            exercise(redis, root, False)
            exercise(redis, root, True)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("usage with assertions: verify.py /path/to/redis-server /path/to/redis-cli")
    with TemporaryDirectory(prefix="redis-consumer-retirement-") as tmp:
        run(*sys.argv[1:], Path(tmp))
