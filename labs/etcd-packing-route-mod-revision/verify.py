from base64 import b64encode, b64decode
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
from urllib.request import build_opener, ProxyHandler, Request


def free_ports():
    with socket.socket() as a, socket.socket() as b:
        for s in (a, b):
            s.bind(("127.0.0.1", 0))
        return a.getsockname()[1], b.getsockname()[1]


def encode(text):
    return b64encode(text.encode()).decode()


def run(endpoint, member):
    opener = build_opener(ProxyHandler({}))
    routes = {k: encode("/lab/packing/" + k) for k in ("version", "mod")}
    def post(path, data):
        req = Request(endpoint + path, json.dumps(data).encode(), {"Content-Type": "application/json"})
        with opener.open(req, timeout=1) as res:
            return json.load(res)

    deadline = time.monotonic() + 10
    while True:
        try:
            members = post("/v3/cluster/member/list", {}).get("members", [])
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)
            continue
        assert len(members) == 1 and members[0].get("name") == member, members
        break

    def put(key, value):
        post("/v3/kv/put", {"key": key, "value": encode(value)})

    def read(key):
        kv, = post("/v3/kv/range", {"key": key})["kvs"]
        return (kv["version"], kv["create_revision"], kv["mod_revision"],
                b64decode(kv["value"]).decode())

    def change_if(key, target, expected, new):
        field = {"VERSION": "version", "MOD": "mod_revision"}[target]
        result = post("/v3/kv/txn", {
            "compare": [{"key": key, "result": "EQUAL", "target": target, field: expected}],
            "success": [{"request_put": {"key": key, "value": encode(new)}}],
        })
        return result.get("succeeded", False)

    for key in routes.values():
        put(key, "east:4")
        old = read(key)
        post("/v3/kv/deleterange", {"key": key})
        put(key, "west:7")
        relaunched = read(key)
        assert old[0] == relaunched[0] == "1" and int(old[2]) < int(relaunched[2])
        if key == routes["version"]:
            assert change_if(key, "VERSION", old[0], "east:2")
            assert read(key)[-1] == "east:2"
            print("old version=1 accepted after recreation, route wrongly becomes east:2")
            continue
        assert not change_if(key, "MOD", old[2], "east:2")
        assert read(key) == relaunched
        print("old mod_revision rejected; recreated route stays west:7")
        assert change_if(key, "MOD", relaunched[2], "west:9")
        updated = read(key)
        assert updated[1] == relaunched[1] and updated[2] != relaunched[2]
        assert not change_if(key, "MOD", relaunched[2], "west:5")
        assert read(key)[-1] == "west:9"
        print("fresh revision accepted west:9; same-generation stale write rejected")


def main(exercise=run, *, restore_from=None):
    prog = shutil.which(os.environ.get("ETCD_BIN", "etcd"))
    if not prog:
        raise SystemExit("Set ETCD_BIN to a local etcd executable.")
    print(subprocess.check_output([prog, "--version"], text=True, timeout=5).splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="etcd-packing-revision-") as tmp:
        root = Path(tmp)
        name = root.name
        client, peer = [f"http://127.0.0.1:{p}" for p in free_ports()]
        args = [prog, "--name", name, "--data-dir", str(root / "data"),
                "--listen-client-urls", client, "--advertise-client-urls", client,
                "--listen-peer-urls", peer, "--initial-advertise-peer-urls", peer,
                "--initial-cluster", f"{name}={peer}", "--initial-cluster-token", name]
        log_path = root / "etcd.log"
        with log_path.open("wb") as log:
            env = {k: v for k, v in os.environ.items() if not k.startswith("ETCD_")}
            if restore_from is not None:
                # Rebuild in this launcher's fresh directory with a new member identity.
                utility = Path(prog).with_name("etcdutl")
                subprocess.run([str(utility), "snapshot", "restore", str(restore_from),
                                "--data-dir", str(root / "data"), "--name", name,
                                "--initial-cluster", f"{name}={peer}",
                                "--initial-advertise-peer-urls", peer,
                                "--initial-cluster-token", name],
                               stdout=log, stderr=log, env=env, check=True, timeout=20)
            process = subprocess.Popen(args, stdout=log, stderr=log, env=env)
            try:
                exercise(client, name)
            except (AssertionError, OSError):
                print(log_path.read_text()[-5000:])
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)


if __name__ == "__main__":
    main()
