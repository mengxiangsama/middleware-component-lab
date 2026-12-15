"""Race two independent publishers against a real disposable etcd, then interrupt each side of approval."""
from contextlib import contextmanager
from multiprocessing import get_context
import signal

from admission import ACTIVE, Conflict, Gateway, encode, plan_key
from publishers import bundle_dir, deploy, plan
from release import Quotas
from verify_etcd import DEMAND, V1, V2, exercise, isolated_etcd, must_raise, pause_before_txn

OTHER = {"east": b"warehouses: {east: 18}\n", "west": b"warehouses: {west: 24}\n"}
V3 = {"east": b"warehouses: {east: 6}\n", "west": b"warehouses: {west: 15}\n"}


def writer(port, root, before, revision, files, pipe, after):
    class Paused(Gateway):
        def put_if(self, key, value, conditions):
            assert key == ACTIVE and conditions == [(ACTIVE, before)]
            if not after:
                pause("STAGED")
            applied = super().put_if(key, value, conditions)
            if after:
                assert applied
                pause("APPLIED")
            return applied

    def pause(phase):
        pipe.send(phase)
        if not pipe.poll(15) or pipe.recv() != "GO":
            raise TimeoutError("publisher not released")

    with pipe:
        try:
            result = deploy(Paused(port), root, revision, files,
                            expected=revision-1, expected_mod=before)
        except Conflict:
            result = "CONFLICT"
        pipe.send(result)


def receive(channel):
    if not channel.poll(10):
        raise TimeoutError("publisher did not reach test checkpoint")
    return channel.recv()


@contextmanager
def paused_writer(db, root, before, revision, files, *, after=False):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=writer, args=(db.port, root, before, revision, files, child, after))
    process.start()
    child.close()
    try:
        assert receive(parent) == ("APPLIED" if after else "STAGED")
        yield parent, process
    finally:
        parent.close()
        process.join(timeout=3)
        if process.is_alive():
            process.kill()
            process.join(timeout=3)
        assert not process.is_alive()
        process.close()


def interrupt(process):
    process.kill()
    process.join(timeout=5)
    assert process.exitcode == -signal.SIGKILL


def finish(channel, process):
    channel.send("GO")
    outcome = receive(channel)
    process.join(timeout=5)
    assert process.exitcode == 0
    return outcome


def confirm(db, root, attempt, revision, units):
    record, replayed = plan(db, root, attempt, DEMAND)
    assert not replayed and record["revision"] == revision
    assert record["approval_mod"] == db.read(ACTIVE)[0]
    assert record["picked"] == dict(zip(("east", "west"), units))
    assert db.read(plan_key(attempt))[1] == record
    return record


def check(db, root):
    assert deploy(db, root, 1, V1, expected=0, expected_mod=0) == "APPROVED"
    original = db.read(ACTIVE)
    v1 = original[0]

    # Both v2 candidates have passed validation and read the very same approval.
    # Let the tighter release win, then allow the slower publisher to send its CAS.
    with (paused_writer(db, root, v1, 2, OTHER) as slow,
          paused_writer(db, root, v1, 2, V2) as fast):
        assert len(list(root.iterdir())) == 3
        assert db.read(ACTIVE) == original
        old = confirm(db, root, "before", 1, (12, 30))
        assert finish(*fast) == "APPROVED"
        winner = db.read(ACTIVE)
        assert winner[0] > v1
        confirm(db, root, "during", 2, (9, 21))
        assert finish(*slow) == "CONFLICT"
        assert db.read(ACTIVE) == winner
        confirm(db, root, "after", 2, (9, 21))
    print("PASS two publishers: staged v2 18/24 and 9/21, old=12/30, winner=9/21, late=CONFLICT")

    # The same bytes can reuse an immutable directory, without rewriting its files.
    live = bundle_dir(root, winner[1])
    inodes = {p.name: p.stat().st_ino for p in live.iterdir()}
    assert deploy(db, root, 2, V2, expected=1, expected_mod=v1) == "REPLAY"
    assert {p.name: p.stat().st_ino for p in live.iterdir()} == inodes
    assert db.read(ACTIVE) == winner
    assert plan(db, root, "before", DEMAND) == (old, True)
    must_raise(Conflict, plan, db, root, "before", dict(DEMAND, east=39))
    print("PASS replay: unchanged files and approval, original attempt still 12/30, changed demand rejected")

    with paused_writer(db, root, winner[0], 3, V3) as (_, process):
        interrupt(process)
    assert len(list(root.iterdir())) == 4 and db.read(ACTIVE) == winner
    confirm(db, root, "interrupted", 2, (9, 21))
    print("PASS killed before approval: staged v3 ignored, new attempt still 9/21")

    def cutover():
        assert deploy(db, root, 3, V3, expected=2, expected_mod=winner[0]) == "APPROVED"

    pause_before_txn(db, root, "late", cutover, submit=plan)
    assert len(list(root.iterdir())) == 4
    current = confirm(db, root, "late", 3, (6, 15))
    print("PASS retry: v3 reused, delayed v2 plan absent, same attempt registered 6/15")

    # Recreate the approval with identical bytes. Business revision alone is insufficient.
    mod, approval = db.read(ACTIVE)
    db.post("kv/deleterange", {"key": encode(ACTIVE)})
    assert db.put_if(ACTIVE, approval, [(ACTIVE, 0)])
    replacement = db.read(ACTIVE)
    assert replacement[0] > mod and replacement[1] == approval
    must_raise(Conflict, deploy, db, root, 4, OTHER, expected=3, expected_mod=mod)
    assert db.read(ACTIVE) == replacement
    confirm(db, root, "recreated", 3, (6, 15))
    print("PASS recreated approval: stale v4 edit rejected despite identical v3 value")

    # Inject local damage only in the disposable fixture, leaving older candidates intact.
    active = bundle_dir(root, approval)
    west = active / "west.yaml"
    west.write_bytes(OTHER["west"])
    must_raise(ValueError, plan, db, root, "damaged", DEMAND)
    assert db.read(plan_key("damaged")) == (0, None)
    assert plan(db, root, "late", DEMAND) == (current, True)
    assert Quotas(live).reload().revision == 2
    must_raise(ValueError, deploy, db, root, 3, V3, expected=3, expected_mod=replacement[0])
    assert west.read_bytes() == OTHER["west"] and db.read(ACTIVE) == replacement
    print("PASS damaged v3: no fallback to v2, no new plan, prior receipt unchanged")

    # An operator reviews the original 6/15 bytes and issues a NEW business revision.
    # Kill the publisher after etcd replies, before deploy can report its result.
    with paused_writer(db, root, replacement[0], 4, V3, after=True) as (_, process):
        interrupt(process)
    recovered = db.read(ACTIVE)
    assert recovered[0] > replacement[0] and recovered[1]["revision"] == 4
    assert deploy(db, root, 4, V3, expected=3, expected_mod=replacement[0]) == "REPLAY"
    assert db.read(ACTIVE) == recovered
    confirm(db, root, "damaged", 4, (6, 15))
    print("PASS killed after approval: v4 visible, repeat=REPLAY, recovered attempt=6/15")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions")
    isolated_etcd(lambda endpoint, member: exercise(endpoint, member, run=check))
