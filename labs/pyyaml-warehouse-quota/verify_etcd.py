"""Exercise the actual etcd gateway and local two-warehouse YAML files."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import time
from urllib.parse import urlsplit

from admission import ACTIVE, Blocked, Conflict, Gateway, approve, encode, plan_key, register
from release import Quotas, publish

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "etcd-packing-route-mod-revision"))
from verify import main as isolated_etcd  # Reuse the disposable loopback server launcher.


DEMAND = {"east": 40, "west": 40}
V1 = {"east": b"warehouses: {east: 12}\n", "west": b"warehouses: {west: 30}\n"}
V2 = {"east": b"warehouses: {east: 9}\n", "west": b"warehouses: {west: 21}\n"}


def must_raise(error, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except error:
        return
    raise AssertionError(f"expected {error}")


def cold_reader(port, root):
    plain = Quotas(root).reload()
    assert [plain.pick(w, 40) for w in ("east", "west")] == [12, 30]
    db = Gateway(port)
    must_raise(Blocked, register, db, root, "cold", DEMAND)
    assert db.read(plan_key("cold")) == (0, None)
    print("PASS restart: files alone=12/30, approved=9/21, stale plan absent")


def pause_before_txn(db, root, attempt, change, *, submit=register):
    ready, resume = Event(), Event()

    class SlowWorker(Gateway):
        def put_if(self, key, value, conditions):
            ready.set()
            if not resume.wait(8):
                raise TimeoutError("test did not release worker")
            return super().put_if(key, value, conditions)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(submit, SlowWorker(db.port), root, attempt, DEMAND)
        try:
            assert ready.wait(5)
            change()
        finally:
            resume.set()
        must_raise(Blocked, pending.result, timeout=5)
    assert db.read(plan_key(attempt)) == (0, None)


def without_reply(db, observed_key, *, previous_mod=0):
    """Send one real transaction, let another connection observe it, skip the response."""
    class Unread(Gateway):
        def post(self, path, payload):
            if path != "kv/txn":
                return super().post(path, payload)
            with closing(HTTPConnection("127.0.0.1", self.port, timeout=3)) as client:
                client.request("POST", "/v3/kv/txn", json.dumps(payload),
                               {"Content-Type": "application/json"})
                # Observe the commit independently. Never consume the sender's response.
                deadline = time.monotonic() + 4
                while db.read(observed_key)[0] == previous_mod:
                    if time.monotonic() > deadline:
                        raise AssertionError("commit not observed")
                    time.sleep(0.02)
            raise ConnectionAbortedError("fixture closed without reading the reply")

    return Unread(db.port)


def lose_reply(db, root):
    must_raise(ConnectionAbortedError, register, without_reply(db, plan_key("lost")),
               root, "lost", DEMAND)
    mod, receipt = db.read(plan_key("lost"))
    assert receipt["picked"] == {"east": 12, "west": 30}
    return mod, receipt


def compete(db, root):
    meeting = Barrier(2, timeout=5)

    class RacingWorker(Gateway):
        def put_if(self, key, value, conditions):
            meeting.wait()
            return super().put_if(key, value, conditions)

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(register, RacingWorker(db.port), root, "race", DEMAND) for _ in range(2)]
        outcomes = [job.result(timeout=8) for job in jobs]
    assert sorted(replayed for _, replayed in outcomes) == [False, True]
    plan, _ = outcomes[0]
    assert plan == outcomes[1][0] == db.read(plan_key("race"))[1]
    assert plan["revision"] == 2 and plan["picked"] == {"east": 9, "west": 21}
    print("PASS race: two workers, created=1 replayed=1, registered=9/21")


def check(db, root):
    publish(root, 1, V1)
    must_raise(Blocked, register, db, root, "missing", DEMAND)
    assert db.read(plan_key("missing")) == (0, None)
    assert approve(db, 1, V1, expected=0) == "APPROVED"
    first = db.read(ACTIVE)
    assert approve(db, 1, V1, expected=0) == "REPLAY" and db.read(ACTIVE) == first
    must_raise(Conflict, approve, db, 1, V2, expected=1)
    lost = lose_reply(db, root)

    pause_before_txn(db, root, "late", lambda: approve(db, 2, V2, expected=1))
    must_raise(Conflict, approve, db, 1, V1, expected=2)
    print("PASS cutover: approved v2 between validation and write, delayed v1 plan absent")

    publish(root, 2, V2)
    retried, replay = register(db, root, "late", DEMAND)
    assert not replay and retried["revision"] == 2 and retried["picked"] == {"east": 9, "west": 21}
    assert db.read(plan_key("late"))[1] == retried
    print("PASS retry: uncommitted attempt recalculated under v2, registered=9/21")
    normal, replay = register(db, root, "normal", {"east": 4, "west": 40})
    assert not replay and normal["picked"] == {"east": 4, "west": 21}
    # Restore every local file, including the old manifest, bypassing the live publisher.
    backup = root / "backup"
    backup.mkdir()
    publish(backup, 1, V1)
    for file in backup.iterdir():
        file.replace(root / file.name)
    sys.stdout.flush()
    subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--cold",
                    str(db.port), str(root)], check=True, timeout=12)
    assert db.read(plan_key("cold")) == (0, None)
    assert register(db, root, "lost", DEMAND) == (lost[1], True)
    must_raise(Conflict, register, db, root, "lost", dict(DEMAND, east=39))
    assert db.read(plan_key("lost")) == lost
    print("PASS unread reply: original v1 receipt unchanged after cutover, changed demand rejected")

    other = root / "other"
    other.mkdir()
    publish(other, 2, V1)
    must_raise(Blocked, register, db, other, "wrong", DEMAND)
    publish(other, 3, V2)
    must_raise(Blocked, register, db, other, "future", DEMAND)
    for name in ("wrong", "future"):
        assert db.read(plan_key(name)) == (0, None)
    print("PASS approval: missing, same revision different bytes, unapproved higher revision blocked")

    publish(root, 2, V2)
    compete(db, root)

    def recreate():
        before, value = db.read(ACTIVE)
        db.post("kv/deleterange", {"key": encode(ACTIVE)})
        assert approve(db, 2, V2, expected=0) == "APPROVED"
        after, replacement = db.read(ACTIVE)
        assert after > before and replacement == value

    pause_before_txn(db, root, "recreated", recreate)
    print("PASS recreate: same approved content, new mod_revision, old write rejected")
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))  # Reserved, deliberately not listening.
        offline = Gateway(unavailable.getsockname()[1])
        must_raise((ConnectionRefusedError, TimeoutError), register, offline, root, "offline", DEMAND)
    assert db.read(plan_key("offline")) == (0, None)
    fixed, replay = register(db, root, "offline", DEMAND)
    assert not replay and fixed["picked"] == {"east": 9, "west": 21}
    print("PASS recovery: unreachable endpoint stopped work, original attempt registered 9/21 after recovery")


def exercise(endpoint, member, *, run=check):
    db = Gateway(urlsplit(endpoint).port)
    deadline = time.monotonic() + 10
    while True:
        try:
            members = db.post("cluster/member/list", {}).get("members", [])
            assert [m["name"] for m in members] == [member]
            break
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)
    with TemporaryDirectory(prefix="warehouse-approved-") as tmp:
        run(db, Path(tmp))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions")
    if len(sys.argv) == 4 and sys.argv[1] == "--cold":
        cold_reader(int(sys.argv[2]), Path(sys.argv[3]))
    elif len(sys.argv) == 1:
        isolated_etcd(exercise)
    else:
        raise SystemExit("run verify_etcd.py without arguments")
