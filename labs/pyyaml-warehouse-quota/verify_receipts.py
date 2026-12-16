"""Publish real quota changes and reconcile their identity after later approvals."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
from threading import Barrier

from admission import ACTIVE, Blocked, Conflict, Gateway, approval_identity, encode
from publishers import deploy, plan
from receipts import lookup, publish, receipt_key
from release import validate_bundle
from verify_etcd import DEMAND, V1, V2, exercise, isolated_etcd, must_raise, without_reply
from verify_publishers import OTHER, V3, confirm


def check_compaction(db, old_mod, current_mod, original, *, key=ACTIVE):
    request = {"key": encode(key), "revision": str(old_mod)}
    historical, = db.post("kv/range", request)["kvs"]
    assert json.loads(b64decode(historical["value"])) == original
    db.post("kv/compaction", {"revision": str(current_mod)})
    # Distinguish compaction from a network error or a missing approval.
    with closing(HTTPConnection("127.0.0.1", db.port, timeout=3)) as conn:
        conn.request("POST", "/v3/kv/range", json.dumps(request), {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            error = json.load(response)
            assert response.status != 200 and "required revision has been compacted" in error["message"]


def race(db, root, revision, edits):
    base, active = db.read(ACTIVE)
    both_staged = Barrier(2, timeout=6)

    class Together(Gateway):
        def put_many_if(self, values, conditions):
            both_staged.wait()
            return super().put_many_if(values, conditions)

    def edit(item):
        name, files = item
        try:
            return publish(Together(db.port), root, name, revision, files,
                           expected=active["revision"], expected_mod=base)
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(edit, edits))
    mod, approved = db.read(ACTIVE)
    assert mod > base and approved["revision"] == revision
    assert results.count((mod, False)) == 1
    for (name, files), outcome in zip(edits, results):
        candidate = approval_identity(validate_bundle(revision, files))
        stored_mod, stored = lookup(db, name)
        if outcome is None and stored_mod == 0:
            assert stored is None and edits[0][0] != edits[1][0]
        else:
            assert stored_mod == mod and stored["approved"] == approved
            assert (candidate == approved) == (outcome is not None)
    return mod, results


def check(db, root):
    # Explicit bootstrap with the original content-only publisher.
    assert deploy(db, root, 1, V1, expected=0, expected_mod=0) == "APPROVED"
    first, _ = db.read(ACTIVE)
    base = dict(expected=1, expected_mod=first)
    key = receipt_key("tighten")
    assert lookup(db, "tighten") == (0, None)
    must_raise(ValueError, publish, db, root, "partial", 2, {"east": V2["east"]}, **base)
    assert lookup(db, "partial") == (0, None) and db.read(ACTIVE)[0] == first
    must_raise(ConnectionAbortedError, publish, without_reply(db, key), root, "tighten", 2, V2, **base)
    second, approved = db.read(ACTIVE)
    receipt = lookup(db, "tighten")
    assert second > first and receipt == (second, {"request": "tighten", **base, "approved": approved})
    assert approved["revision"] == 2
    before = confirm(db, root, "batch-a", 2, (9, 21))
    print("PASS unread v2 response: approval and receipt at same revision, batch-a=9/21")

    # Another editor submitting the same bytes cannot claim the first success.
    assert deploy(db, root, 2, V2, **base) == "REPLAY"
    must_raise(Conflict, publish, db, root, "other", 2, V2, **base)
    assert lookup(db, "other") == (0, None) and db.read(ACTIVE) == (second, approved)
    print("PASS identical v2: content-only REPLAY, different publication id has no receipt")

    third, replay = publish(db, root, "next", 3, V3, expected=2, expected_mod=second)
    latest = db.read(ACTIVE)
    assert not replay and latest[0] == third > second
    check_compaction(db, second, third, approved)
    assert lookup(db, "tighten") == receipt
    assert publish(db, root, "tighten", 2, V2, **base) == (second, True)
    must_raise(Conflict, publish, db, root, "tighten", 2, OTHER, **base)
    must_raise(Conflict, publish, db, root, "tighten", 2, V2, expected=1, expected_mod=third)
    must_raise(Conflict, publish, db, root, "tighten", 4, V2, expected=3, expected_mod=third)
    assert lookup(db, "tighten") == receipt and db.read(ACTIVE) == latest
    assert plan(db, root, "batch-a", DEMAND) == (before, True)
    confirm(db, root, "batch-b", 3, (6, 15))
    print("PASS compacted v2 history: original receipt replayed, changed edit rejected")
    print("PASS active v3 unchanged: batch-a replay=9/21, new batch-b=6/15")

    fourth, same = race(db, root, 4, [("one", V2), ("one", V2)])
    assert same.count((fourth, True)) == 1
    fifth, distinct = race(db, root, 5, [("left", V3), ("right", V3)])
    assert fifth > fourth and distinct.count(None) == 1
    assert sum(bool(lookup(db, name)[0]) for name in ("left", "right")) == 1
    sixth, mixed = race(db, root, 6, [("shared", V2), ("shared", OTHER)])
    assert sixth > fifth and mixed.count(None) == 1
    print("PASS concurrent edits: same id same bytes replay; distinct ids or changed bytes one winner only")

    db.post("kv/deleterange", {"key": encode(ACTIVE)})
    assert lookup(db, "tighten") == receipt
    must_raise(Blocked, publish, db, root, "restore", 7, V1, expected=6, expected_mod=sixth)
    assert db.read(ACTIVE) == lookup(db, "restore") == (0, None)
    print("PASS missing active key: historical receipt readable, no new approval or receipt")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions")
    isolated_etcd(lambda endpoint, member: exercise(endpoint, member, run=check))
