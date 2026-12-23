"""Redis 8.2 multi-group stream reclamation and isolated SQLite receipts."""
from contextlib import closing
import json
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

def interrupted(*_):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, interrupted)
redis = Path(sys.argv[1]).resolve()
with closing(socket.socket()) as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]


def command(*args):
    output = subprocess.check_output(
        [str(redis/"redis-cli"), "-h", "127.0.0.1", "-p", str(port), "-2", "--json", *args],
        stderr=subprocess.STDOUT, text=True, timeout=3)
    return json.loads(output)


def start(key, *groups):
    for group in groups:
        assert command("XGROUP","CREATE",key,group,"0","MKSTREAM") == "OK"
    assert command("XADD",key,"1-0","event","SHIP-7","units","12") == "1-0"


def read(key, group, consumer):
    return command("XREADGROUP","GROUP",group,consumer,"COUNT","1","STREAMS",key,">")


def one(key, group, consumer):
    response = read(key,group,consumer)
    assert response == [[key, [["1-0", ["event","SHIP-7","units","12"]]]]], response
    return response[0][1][0]


def load_row(db, scope, group, row):
    id, fields = row
    assert id == "1-0"
    values = dict(zip(fields[::2], fields[1::2]))
    with closing(sqlite3.connect(db)) as c, c:
        wrote = c.execute("""INSERT INTO receipt VALUES (?,?,?,?)
          ON CONFLICT(scenario,group_name,event_id) DO NOTHING""",
          (scope,group,values["event"],int(values["units"]))).rowcount
        assert c.execute("SELECT units FROM receipt WHERE scenario=? AND group_name=? AND event_id=?",
                         (scope,group,values["event"])).fetchone() == (int(values["units"]),)
        return wrote


def summary(db, scope):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT group_name,SUM(units) FROM receipt WHERE scenario=? GROUP BY group_name ORDER BY group_name",
                         (scope,)).fetchall()


def exercise(db):
    with closing(sqlite3.connect(db)) as c:
        c.execute("""CREATE TABLE receipt(scenario TEXT NOT NULL, group_name TEXT NOT NULL,
          event_id TEXT NOT NULL, units INT NOT NULL, PRIMARY KEY(scenario,group_name,event_id))""")
        c.commit()

    start("bad","warehouse","billing")
    assert load_row(db,"bad","warehouse",one("bad","warehouse","w")) == 1
    assert command("XACK","bad","warehouse","1-0") == 1
    assert command("XDEL","bad","1-0") == 1
    assert read("bad","billing","b") is None
    assert summary(db,"bad") == [("warehouse",12)]
    print("XACK + XDEL: warehouse=12, billing has no message or receipt")

    start("guarded","warehouse","billing")
    assert load_row(db,"guarded","warehouse",one("guarded","warehouse","w")) == 1
    assert command("XPENDING","guarded","billing")[0] == 0   # not read, not acknowledged
    assert command("XACKDEL","guarded","warehouse","ACKED","IDS","1","1-0") == [2]
    assert command("XLEN","guarded") == 1
    assert command("XPENDING","guarded","warehouse")[0] == 0
    # Billing commits but its first worker leaves without acknowledging.
    assert load_row(db,"guarded","billing",one("guarded","billing","b-old")) == 1
    assert command("XPENDING","guarded","billing")[0] == 1
    claim = command("XAUTOCLAIM","guarded","billing","b-new","0","0-0","COUNT","1")
    assert claim == ["0-0", [["1-0",["event","SHIP-7","units","12"]]], []], claim
    assert load_row(db,"guarded","billing",claim[1][0]) == 0
    assert command("XACKDEL","guarded","billing","ACKED","IDS","1","1-0") == [1]
    assert command("XLEN","guarded") == 0
    assert command("XPENDING","guarded","billing")[0] == 0
    assert summary(db,"guarded") == [("billing",12),("warehouse",12)]
    print("ACKED replies 2 then 1; both groups=12, billing redelivery inserts 0")

    start("omitted","warehouse")
    assert load_row(db,"omitted","warehouse",one("omitted","warehouse","w")) == 1
    assert command("XACKDEL","omitted","warehouse","ACKED","IDS","1","1-0") == [1]
    assert command("XGROUP","CREATE","omitted","billing","0") == "OK"
    assert read("omitted","billing","b") is None
    assert summary(db,"omitted") == [("warehouse",12)]
    print("billing registered after deletion: no backfill from this stream")


with tempfile.TemporaryDirectory(prefix="redis-ack-all-") as temp:
    root = Path(temp)
    with (root/"redis.log").open("w+") as log:
        proc = subprocess.Popen([str(redis/"redis-server"), "--bind", "127.0.0.1", "--port", str(port),
                                 "--protected-mode","yes", "--save", "", "--appendonly", "no", "--dir", temp],
                                stdout=log, stderr=log, cwd=temp)
        try:
            until = time.monotonic()+8
            while proc.poll() is None and time.monotonic() < until:
                try:
                    if command("PING") == "PONG":
                        break
                except subprocess.CalledProcessError:
                    time.sleep(.08)
            else:
                log.seek(0)
                raise RuntimeError(log.read()[-2000:])
            print(subprocess.check_output([str(redis/"redis-server"), "--version"], text=True).strip())
            print("SQLite", sqlite3.sqlite_version)
            exercise(root/"receipts.db")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(3)
