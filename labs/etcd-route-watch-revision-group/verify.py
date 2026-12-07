#!/usr/bin/env python3
from base64 import b64decode, b64encode
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.request import ProxyHandler, Request, build_opener

PREFIX = "/test/routes/"
END = "/test/routes0"
INITIAL = {"east": "open", "west": "closed"}

def encode(value):
    return b64encode(value.encode()).decode()

def endpoints():
    with socket.socket() as client, socket.socket() as peer:
        for item in (client, peer):
            item.bind(("127.0.0.1", 0))
        return tuple(f"http://127.0.0.1:{s.getsockname()[1]}" for s in (client, peer))

def exercise(url, name, path):
    opener = build_opener(ProxyHandler({}))

    def rpc(route, payload):
        return opener.open(Request(url + "/v3/" + route, json.dumps(payload).encode(),
                                  {"Content-Type": "application/json"}), timeout=2)

    def post(route, payload):
        with rpc(route, payload) as response:
            return json.load(response)

    deadline = time.monotonic() + 12
    while True:
        try:
            member_reply = post("cluster/member/list", {})
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.08)
        else:
            assert [m["name"] for m in member_reply["members"]] == [name]
            break

    def put(k, v):
        return {"key": encode(PREFIX + k), "value": encode(v)}

    def values(kv):
        return b64decode(kv["key"]).decode().removeprefix(PREFIX), b64decode(kv["value"]).decode()

    def watch(revision):
        payload = {"create_request": {"key": encode(PREFIX), "range_end": encode(END),
                                       "start_revision": str(revision)}}
        with rpc("watch", payload) as response:
            for raw in response:
                result = json.loads(raw)["result"]
                assert not result.get("canceled"), result
                if result.get("events"):
                    return [(int(e["kv"]["mod_revision"]), *values(e["kv"])) for e in result["events"]]
        raise AssertionError("watch ended without an event")

    for k, v in INITIAL.items():
        post("kv/put", put(k, v))
    scope = {"key": encode(PREFIX), "range_end": encode(END)}
    snapshot = post("kv/range", scope)
    baseline = int(snapshot["header"]["revision"])
    assert dict(map(values, snapshot["kvs"])) == INITIAL

    changes = [("east", "closed"), ("west", "open")]
    swap = post("kv/txn", {"success": [{"request_put": put(k, v)} for k, v in changes]})
    revision = int(swap["header"]["revision"])
    assert swap["succeeded"] and revision == baseline + 1
    marker = post("kv/put", put("check", "new"))
    latest = int(marker["header"]["revision"])
    reply = watch(baseline + 1)
    batch = [event for event in reply if event[0] == revision]
    assert sorted(batch) == sorted((revision, k, v) for k, v in changes), reply
    assert all(event[0] in (revision, latest) for event in reply)
    assert reply == sorted(reply, key=lambda event: event[0]), reply

    # Faulty consumer applies one event yet claims the whole revision.
    partial = INITIAL | {batch[0][1]: batch[0][2]}
    assert partial != dict(changes)
    assert watch(revision + 1) == [(latest, "check", "new")]
    # Resuming the previous checkpoint replays *both* siblings.
    replay = [event for event in watch(baseline + 1) if event[0] == revision]
    assert replay == batch

    def create_local():
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE IF NOT EXISTS routes(k TEXT PRIMARY KEY, value TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS cursor(rev INTEGER)")
        return con

    def persisted():
        db = create_local()
        try:
            return dict(db.execute("SELECT * FROM routes")), db.execute("SELECT rev FROM cursor").fetchone()[0]
        finally:
            db.close()

    db = create_local()
    try:
        with db:
            db.executemany("INSERT INTO routes VALUES(?,?)", INITIAL.items())
            db.execute("INSERT INTO cursor VALUES(?)", (baseline,))
        _, key, value = replay[0]
        db.execute("UPDATE routes SET value=? WHERE k=?", (value, key))
        db.rollback()  # interrupted group never persisted and never advances the cursor
        assert persisted() == (INITIAL, baseline)
        with db:
            db.executemany("UPDATE routes SET value=? WHERE k=?", [(v, k) for _, k, v in replay])
            db.execute("UPDATE cursor SET rev=?", (revision,))
    finally:
        db.close()
    assert persisted() == (dict(changes), revision)
    assert dict(map(values, post("kv/range", scope)["kvs"])) == dict(changes) | {"check": "new"}
    print(f"cursor={baseline}->{revision}; same_revision_events={batch}; "
          f"reply_revisions={[event[0] for event in reply]}; bad_reconnect={latest}:marker_only; "
          f"rolled_back_partial={INITIAL}; "
          f"committed_cache={persisted()}")

def main():
    binary = shutil.which(os.environ.get("ETCD_BIN", "etcd"))
    if not binary:
        raise SystemExit("Set ETCD_BIN to an official etcd executable.")
    print(subprocess.check_output([binary, "--version"], text=True, timeout=5).splitlines()[0])
    with TemporaryDirectory(prefix="etcd-route-watch-batch-") as temp:
        root = Path(temp)
        client, peer = endpoints()
        member = root.name
        args = [binary, "--name", member, "--data-dir", str(root / "data"),
                "--listen-client-urls", client, "--advertise-client-urls", client,
                "--listen-peer-urls", peer, "--initial-advertise-peer-urls", peer,
                "--initial-cluster", f"{member}={peer}", "--initial-cluster-token", member]
        with (root / "server.log").open("wb") as log:
            env = {k: v for k, v in os.environ.items() if not k.startswith("ETCD_")}
            proc = subprocess.Popen(args, stdout=log, stderr=log, env=env)
            try:
                exercise(client, member, root / "cache.db")
            except Exception:
                print((root / "server.log").read_text()[-3500:])
                raise
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
    print(f"temp_removed={not root.exists()}")

if __name__ == "__main__":
    main()
