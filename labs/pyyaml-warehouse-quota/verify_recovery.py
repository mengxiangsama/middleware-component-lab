"""Restore one old etcd snapshot three times. No two members run together."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

from admission import ACTIVE, Blocked, Conflict, Gateway, plan_key
from publishers import deploy, plan
from recovery import advance, connect, guarded_plan, initialize
from verify_etcd import (DEMAND, V1, V2, exercise, isolated_etcd, must_raise, without_reply)
from verify_publishers import OTHER, V3


def tool(name, *args):
    path = Path(os.environ["ETCD_BIN"]).resolve().with_name(name)
    env = {k: v for k, v in os.environ.items() if not k.startswith("ETCD")}
    return subprocess.run([str(path), *args], capture_output=True, text=True, env=env,
                          check=True, timeout=15).stdout


def stop_before_send():
    class Stop(Gateway):
        def mutate_if(self, *args, **kwargs):
            os._exit(77)  # Process dies after the SQLite commit, before sending to etcd.

    guarded_plan(Stop(int(sys.argv[2])), Path(sys.argv[3]), Path(sys.argv[4]), "crash", DEMAND)


def run(work):
    journal = work / "independent.db"
    backup = work / "old-yaml"
    snapshot = work / "old.db"
    old_journal = work / "old-journal.db"
    initialize(journal, 1, V1)
    saved = {}

    def submit(db, root, name):
        return guarded_plan(db, root, journal, name, DEMAND)

    def seed(db, root):
        assert deploy(db, root, 1, V1, expected=0, expected_mod=0) == "APPROVED"
        saved["early"], repeated = submit(db, root, "early")
        assert not repeated and saved["early"]["picked"] == {"east": 12, "west": 30}
        shutil.copytree(root, backup)
        tool("etcdctl", f"--endpoints=http://127.0.0.1:{db.port}", "snapshot", "save", str(snapshot))
        assert snapshot.stat().st_size > 0
        with closing(connect(journal)) as source, closing(sqlite3.connect(old_journal)) as target:
            source.backup(target)

        # Independent trusted input, never copied out of a restored database.
        advance(journal, 2, V2)
        must_raise(Blocked, submit, db, root, "before-cutover")
        assert deploy(db, root, 2, V2, expected=1, expected_mod=db.read(ACTIVE)[0]) == "APPROVED"
        saved["v2"] = db.read(ACTIVE)
        after, repeated = submit(db, root, "late")
        assert not repeated and after["picked"] == {"east": 9, "west": 21}
        assert db.read(plan_key("late"))[1] == after

        class Capture(Gateway):
            def post(self, path, payload):
                if path == "kv/txn":
                    saved["request"] = payload
                    raise ConnectionAbortedError("hold a prepared request for the fork test")
                return super().post(path, payload)

        must_raise(ConnectionAbortedError, submit, Capture(db.port), root, "delayed")
        print("PASS snapshot at 12/30; independent approval and late plan advanced to 9/21")

    def fork(db, root):
        shutil.copytree(backup, root, dirs_exist_ok=True)
        assert deploy(db, root, 2, OTHER, expected=1, expected_mod=db.read(ACTIVE)[0]) == "APPROVED"
        mod, different = db.read(ACTIVE)
        previous_mod, original = saved["v2"]
        assert mod == previous_mod and different != original and different["revision"] == 2
        must_raise(Blocked, submit, db, root, "same-version")
        assert db.read(plan_key("same-version")) == (0, None)
        # Replay the exact conditional write at a different recovered member.
        request = saved["request"]
        assert not db.post("kv/txn", request).get("succeeded", False)
        assert db.read(plan_key("delayed")) == (0, None)
        only_mod = [c for c in request["compare"] if c["target"] != "VALUE"]
        assert len(only_mod) == 2 and db.post("kv/txn", dict(request, compare=only_mod))["succeeded"]
        assert db.read(plan_key("delayed"))[1]["picked"] == {"east": 9, "west": 21}
        print("PASS restored v2=18/24 reuses mod_revision; MOD alone admits 9/21, VALUE blocks")

    def recovered(db, root):
        shutil.copytree(backup, root, dirs_exist_ok=True)
        assert db.read(ACTIVE)[1]["revision"] == 1
        assert db.read(plan_key("late")) == (0, None)
        control, replay = plan(db, root, "control", DEMAND)
        assert not replay and control["picked"] == {"east": 12, "west": 30}
        must_raise(Blocked, submit, db, root, "control")
        must_raise(Blocked, submit, db, root, "fresh")
        assert db.read(plan_key("fresh")) == (0, None)
        assert submit(db, root, "early") == (saved["early"], True)
        print("PASS double rollback: unguarded 12/30, guarded fresh absent, early receipt replay only")

        must_raise(Conflict, advance, journal, 1, V1)
        must_raise(Conflict, advance, journal, 2, OTHER)
        advance(journal, 2, V2)
        assert deploy(db, root, 2, V2, expected=1, expected_mod=db.read(ACTIVE)[0]) == "APPROVED"
        must_raise(Blocked, submit, db, root, "late")
        must_raise(Conflict, guarded_plan, db, root, journal, "late", dict(DEMAND, east=41))
        assert db.read(plan_key("late")) == (0, None)
        current, repeated = submit(db, root, "fresh")
        assert not repeated and current["picked"] == {"east": 9, "west": 21}
        assert submit(db, root, "fresh") == (current, True)
        print("PASS restore approved files: fresh 9/21 once, missing late receipt still on hold")

        must_raise(ConnectionAbortedError, submit, without_reply(db, plan_key("unread")), root, "unread")
        receipt = db.read(plan_key("unread"))
        assert submit(db, root, "unread") == (receipt[1], True)
        assert db.read(plan_key("unread")) == receipt
        child = subprocess.run([sys.executable, "-B", __file__, "--stop", str(db.port),
                                str(root), str(journal)], timeout=8)
        assert child.returncode == 77
        must_raise(Blocked, submit, db, root, "crash")
        assert db.read(plan_key("crash")) == (0, None)
        missing = work / "missing.db"
        must_raise(sqlite3.OperationalError, guarded_plan, db, root, missing, "offline", DEMAND)
        assert not missing.exists() and db.read(plan_key("offline")) == (0, None)
        print("PASS unread reply replays; pre-send exit holds attempt; missing SQLite never initialized")

        start = Barrier(2, timeout=5)

        def contender():
            start.wait()
            try:
                return "REPLAY" if submit(Gateway(db.port), root, "race")[1] else "CREATED"
            except Blocked:
                return "HOLD"

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(contender) for _ in range(2)]
            outcomes = [job.result(timeout=8) for job in jobs]
        assert outcomes.count("CREATED") == 1
        assert submit(db, root, "race") == (db.read(plan_key("race"))[1], True)
        with closing(connect(journal)) as local:
            assert local.execute("SELECT count(*) FROM attempts WHERE id='race'").fetchone() == (1,)
            assert local.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        print("PASS two workers: one reservation, one creation, retry returns the recorded plan")

        class Switch(Gateway):
            def mutate_if(self, *args, **kwargs):
                assert deploy(db, root, 3, V3, expected=2, expected_mod=db.read(ACTIVE)[0]) == "APPROVED"
                return super().mutate_if(*args, **kwargs)

        must_raise(Blocked, submit, Switch(db.port), root, "crossing")
        assert db.read(plan_key("crossing")) == (0, None)
        advance(journal, 3, V3)
        must_raise(Blocked, submit, db, root, "crossing")
        assert submit(db, root, "new-batch")[0]["picked"] == {"east": 6, "west": 15}
        print("PASS changed approval before write: old attempt held, independent new batch 6/15")

    def triple(db, root):
        # Negative control: a backup of the journal from the same time defeats both checks.
        shutil.copytree(backup, root, dirs_exist_ok=True)
        wrong, replay = guarded_plan(db, root, old_journal, "late", DEMAND)
        assert not replay and wrong["picked"] == {"east": 12, "west": 30}
        assert db.read(plan_key("late"))[1] == wrong
        print("PASS negative control: rolling SQLite back too allows late again at 12/30")

    for check in (seed, fork, recovered, triple):
        isolated_etcd(lambda endpoint, member: exercise(endpoint, member, run=check),
                      restore_from=None if check is seed else snapshot)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions")
    if sys.argv[1:] and sys.argv[1] == "--stop":
        stop_before_send()
    else:
        assert "3.6.8" in tool("etcdctl", "version") and "3.6.8" in tool("etcdutl", "version")
        print("SQLite", sqlite3.sqlite_version)
        with TemporaryDirectory(prefix="quota-restore-") as tmp:
            run(Path(tmp))
