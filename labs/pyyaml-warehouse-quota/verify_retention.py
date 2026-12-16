"""Retire only explicitly released historical quota details on a disposable etcd."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from admission import ACTIVE, Blocked, Conflict, Gateway, encode
from publishers import deploy, plan
from receipts import Retired, lookup, publish, receipt_key
from retention import authorize, permit_key, retire, revoke
from verify_etcd import DEMAND, V1, V2, exercise, isolated_etcd, must_raise, without_reply
from verify_publishers import V3, confirm
from verify_receipts import check_compaction


def unsafe_delete_control(db, root):
    # Deliberately break the invariant on a separate disposable node only.
    assert deploy(db, root, 1, V1, expected=0, expected_mod=0) == "APPROVED"
    first = db.read(ACTIVE)[0]
    old, _ = publish(db, root, "tighten", 2, V2, expected=1, expected_mod=first)
    current, _ = publish(db, root, "next", 3, V3, expected=2, expected_mod=old)
    assert lookup(db, "tighten")[0] == old
    db.post("kv/deleterange", {"key": encode(receipt_key("tighten"))})
    assert lookup(db, "tighten") == (0, None)
    later, replayed = publish(db, root, "tighten", 4, V1, expected=3, expected_mod=current)
    assert not replayed and later > current > old
    assert db.read(ACTIVE)[1]["revision"] == lookup(db, "tighten")[1]["approved"]["revision"] == 4
    print("PASS unsafe deletion: same publication id accepted again, v2 -> v4")


def before_commit(db, change):
    """Run a real competing operation after reads but before the conditional write."""
    class Delayed(Gateway):
        def mutate_if(self, values, conditions, *, delete=()):
            change()
            return super().mutate_if(values, conditions, delete=delete)

    return Delayed(db.port)


def replace_permit(db, name, original):
    key = permit_key(name)
    first = authorize(db, name, original)
    grant = db.read(key)
    assert grant[0] == first
    must_raise(Conflict, authorize, db, name, original, revoked_mod=first)

    def replace():
        revoked = revoke(db, name, first)
        must_raise(Conflict, authorize, db, name, original)
        must_raise(Conflict, retire, db, name, original, first)
        fresh = authorize(db, name, original, revoked_mod=revoked)
        assert fresh > revoked > first

    must_raise(Conflict, retire, before_commit(db, replace), name, original, first)
    current = db.read(key)
    assert current[0] > first and current[1] == grant[1]
    must_raise(Conflict, revoke, db, name, first)
    must_raise(Conflict, retire, db, name, original, first)
    assert db.read(key) == current and lookup(db, name)[0] == original
    print("PASS permit revoked and reissued: stale grant, retire and revoke rejected")
    return current[0]


def competing_workers(db, name, original, permit):
    ready = Barrier(2, timeout=5)

    def run(_):
        return retire(before_commit(db, ready.wait), name, original, permit)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, range(2))) == ["REPLAY", "RETIRED"]
    assert db.read(permit_key(name)) == (0, None)
    assert db.read(receipt_key(name))[1] == {"retired": original, "permit_mod": permit}
    print("PASS two collectors: one RETIRED, one REPLAY, permit consumed")


def value_bytes(db, key):
    row, = db.post("kv/range", {"key": encode(key)})["kvs"]
    return len(b64decode(row["value"]))


def delayed_publisher(db, root):
    # The original caller pauses between the commit and its final lookup.
    class SlowReturn(Gateway):
        def put_many_if(self, values, conditions):
            applied = super().put_many_if(values, conditions)
            assert applied
            sixth = db.read(ACTIVE)[0]
            publish(db, root, "seventh", 7, V3, expected=6, expected_mod=sixth)
            permit = authorize(db, "sixth", sixth)
            assert retire(db, "sixth", sixth, permit) == "RETIRED"
            return applied

    fifth = db.read(ACTIVE)[0]
    must_raise(Retired, publish, SlowReturn(db.port), root, "sixth", 6, V1,
               expected=5, expected_mod=fifth)
    assert db.read(ACTIVE)[1]["revision"] == 7
    print("PASS delayed publisher readback: Retired, not a new approval revision")


def check(db, root):
    assert deploy(db, root, 1, V1, expected=0, expected_mod=0) == "APPROVED"
    base = dict(expected=1, expected_mod=db.read(ACTIVE)[0])
    second, replayed = publish(db, root, "tighten", 2, V2, **base)
    assert not replayed
    key = receipt_key("tighten")
    old = lookup(db, "tighten")
    full_bytes = value_bytes(db, key)
    batch = confirm(db, root, "batch-a", 2, (9, 21))
    must_raise(Blocked, authorize, db, "tighten", second)
    must_raise(ValueError, authorize, db, "tighten", 0)
    third, _ = publish(db, root, "next", 3, V3, expected=2, expected_mod=second)
    active = db.read(ACTIVE)
    must_raise(Conflict, authorize, db, "tighten", third)
    must_raise(Conflict, retire, db, "tighten", second, third)
    assert lookup(db, "tighten") == old and db.read(permit_key("tighten")) == (0, None)
    assert publish(db, root, "tighten", 2, V2, **base) == (second, True)
    print("PASS active v2 protected; v3 alone cannot retire v2, exact edit still replayable")

    permit = replace_permit(db, "tighten", second)
    # The receipt key already exists. Observe its revision changing, not merely its presence.
    lost = without_reply(db, key, previous_mod=second)
    must_raise(ConnectionAbortedError, retire, lost, "tighten", second, permit)
    marker = db.read(key)
    assert marker[0] > permit and marker[1] == {"retired": second, "permit_mod": permit}
    assert db.read(permit_key("tighten")) == (0, None)
    assert retire(db, "tighten", second, permit) == "REPLAY"
    must_raise(Conflict, revoke, db, "tighten", permit)
    assert db.read(key) == marker
    marker_bytes = value_bytes(db, key)
    assert marker_bytes < full_bytes
    print(f"PASS unread retirement reply: value bytes {full_bytes}->{marker_bytes}, permit absent, stable replay")

    check_compaction(db, second, marker[0], old[1], key=key)
    must_raise(Retired, lookup, db, "tighten")
    must_raise(Retired, publish, db, root, "tighten", 2, V2, **base)
    must_raise(Retired, publish, db, root, "tighten", 4, V1, expected=3, expected_mod=third)
    assert db.read(ACTIVE) == active and db.read(key) == marker
    assert lookup(db, "next")[0] == third
    assert plan(db, root, "batch-a", DEMAND) == (batch, True)
    confirm(db, root, "batch-b", 3, (6, 15))
    print("PASS compacted: retired ID blocks original and v4 edits; v3 unchanged, old=9/21 new=6/15")

    # An intervening cutover invalidates the collector's observation, even if v3 is still old.
    fourth, _ = publish(db, root, "fresh", 4, V1, expected=3, expected_mod=third)
    permit = authorize(db, "next", third)

    def cutover():
        publish(db, root, "fifth", 5, V2, expected=4, expected_mod=fourth)

    must_raise(Conflict, retire, before_commit(db, cutover), "next", third, permit)
    assert lookup(db, "next")[0] == third and db.read(permit_key("next"))[0] == permit
    print("PASS cutover before retirement: stale transaction left receipt and permit intact")
    competing_workers(db, "next", third, permit)

    delayed_publisher(db, root)
    permit = authorize(db, "fresh", fourth)
    db.post("kv/deleterange", {"key": encode(ACTIVE)})
    must_raise(Blocked, retire, db, "fresh", fourth, permit)
    assert lookup(db, "fresh")[0] == fourth and db.read(permit_key("fresh"))[0] == permit
    print("PASS missing approval: retained full receipt and permit")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions")
    for case in (unsafe_delete_control, check):
        isolated_etcd(lambda endpoint, member: exercise(endpoint, member, run=case))
