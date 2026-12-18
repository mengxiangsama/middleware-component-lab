"""Real insert exceptions on the two disposable servers in verify_container.py."""
from subprocess import CalledProcessError

from projection_repair import UnsafeRepair, audit, repair
from verify_merge import report_stock
from verify_shards import reconcile


def reject(db, sql):
    try:
        db.query(sql)
    except CalledProcessError as exc:
        if "Code: 469" not in exc.stderr or "pause_sink" not in exc.stderr:
            raise
    else:
        raise AssertionError("the projection should have rejected this insert")


def snapshot(db, table, shop):
    return db.query(f"SELECT * FROM {table} WHERE shop_id={shop} ORDER BY tuple(*)").splitlines()


def totals(left):
    return tuple(report_stock(reconcile(left, shop_id=21, history=h))[1] for h in (True, False))


def check_gap(left, right):
    left.query("INSERT INTO plain_local VALUES (21,101,1,8,0),(21,102,1,5,0),(22,101,9,600,0)")
    right.query("INSERT INTO plain_local VALUES (21,104,1,7,0),(21,105,1,4,0)")
    untouched = snapshot(left, "product_local", 22)
    assert totals(left) == (24, 24)
    for db in (left, right):
        db.query("ALTER TABLE product_local ADD CONSTRAINT pause_sink CHECK shop_id != 21")
    reject(left, "INSERT INTO plain_local VALUES "
                 "(21,101,2,3,0),(21,102,2,9,1),(21,103,1,2,0),(21,103,1,2,0)")
    reject(right, "INSERT INTO plain_local VALUES (21,104,2,1,0),(21,106,1,6,0)")
    peers = (left, right)
    history = [snapshot(db, "plain_local", 21) for db in peers]
    assert list(map(len, history)) == [6, 4]
    assert [len(snapshot(db, "product_local", 21)) for db in peers] == [2, 2]
    assert totals(left) == (16, 24)
    delta = audit(left, right, 21).missing
    assert delta == (((101, 2, 3, 0), (102, 2, 9, 1), (103, 1, 2, 0)),
                     ((104, 2, 1, 0), (106, 1, 6, 0)))
    print("PASS view error 469: history rows=6/4, target rows=2/2, stock=16 vs 24, gaps=3/2")

    left.query("ALTER TABLE product_local DROP CONSTRAINT pause_sink")
    try:
        repair(left, right, 21)
    except CalledProcessError as exc:
        assert "Code: 469" in exc.stderr and "pause_sink" in exc.stderr
    else:
        raise AssertionError("second shard still rejects writes")
    assert audit(left, right, 21).missing == ((), delta[1])
    assert totals(left) == (16, 16)
    assert reconcile(left, shop_id=21, history=True) != reconcile(left, shop_id=21)
    print("PASS second shard failed: both totals=16 but SKU 104 stale and 106 absent, gaps=0/2")

    right.query("ALTER TABLE product_local DROP CONSTRAINT pause_sink")
    assert repair(left, right, 21) == (0, 2)
    after = [snapshot(db, "product_local", 21) for db in peers]
    assert list(map(len, after)) == [5, 4]
    assert "21\t102\t2\t9\t1" in after[0]
    assert repair(left, right, 21) == (0, 0)
    assert after == [snapshot(db, "product_local", 21) for db in peers]
    assert history == [snapshot(db, "plain_local", 21) for db in peers]
    assert untouched == snapshot(left, "product_local", 22)
    assert totals(left) == (16, 16)
    print("PASS retry=0/2, repeat=0/0, deleted SKU 102 retains stock field 9, history unchanged")
    right.query("INSERT INTO plain_local VALUES (21,104,3,2,0)")
    assert not any(audit(left, right, 21).missing)
    assert totals(left) == (17, 17)
    print("PASS new event through restored view: stock=17 on both paths")


def check_guards(left, right):
    # The first shard has a genuine gap in every shop. The second must veto unsafe writes.
    left.query("ALTER TABLE product_local ADD CONSTRAINT pause_sink CHECK shop_id < 40")
    reject(left, "INSERT INTO plain_local SELECT number+40,7,1,2,0 FROM numbers(8)")
    left.query("ALTER TABLE product_local DROP CONSTRAINT pause_sink")
    right.query("INSERT INTO plain_local VALUES "
                "(40,7,1,2,0),(41,7,1,5,0),(42,8,1,2,0),(42,8,1,3,0),"
                "(43,8,1,3,2),(44,8,1,3,0),(45,8,1,3,1),(47,8,1,3,0)")
    right.query("INSERT INTO product_local VALUES (44,8,2,8,0),(46,8,1,8,0),(47,8,1,9,0)")
    right.query("ALTER TABLE product_local ADD CONSTRAINT pause_sink CHECK shop_id != 45")
    reject(right, "INSERT INTO plain_local VALUES (45,8,2,7,1)")
    right.query("ALTER TABLE product_local DROP CONSTRAINT pause_sink")
    right.query("INSERT INTO product_local VALUES (45,8,2,8,1)")

    assert reconcile(left, shop_id=40) == reconcile(left, shop_id=40, history=True)
    assert repair(left, right, 40) == (1, 0)
    print("PASS global rows match but local gap detected and repaired=1/0")
    for shop, reason in [(41, "cross-shard"), (42, "source conflict"), (43, "invalid deletion"),
                         (44, "newer target"), (45, "different payload"), (46, "orphan"),
                         (47, "target conflict")]:
        assert snapshot(left, "plain_local", shop)
        try:
            repair(left, right, shop)
        except UnsafeRepair as exc:
            assert reason in str(exc), exc
        else:
            raise AssertionError(f"unexpected repair for shop {shop}")
        assert not snapshot(left, "product_local", shop)
    print("PASS preflight blocked 7 shops before first write: ties, invalid, ahead, mismatch, orphan")


def check_limits(left, right):
    right.query("INSERT INTO plain_local SELECT 50,number,1,2,0 FROM numbers(501)")
    for peer, shop, reason in [(left, 21, "distinct"), (right, 49, "empty source"),
                               (right, 50, "exceeds repair limit")]:
        try:
            repair(left, peer, shop)
        except UnsafeRepair as exc:
            assert reason in str(exc), exc
        else:
            raise AssertionError(f"unsafe scope accepted for shop {shop}")
    print("PASS duplicate server, empty source and 501 keys rejected")


def check_repair(left, right):
    for db in (left, right):
        db.query("SYSTEM STOP MERGES product_local")
    check_gap(left, right)
    check_guards(left, right)
    check_limits(left, right)
    assert [len(snapshot(db, "product_local", 21)) for db in (left, right)] == [5, 5]
    for db in (left, right):
        db.query("SYSTEM START MERGES product_local")
        db.query("OPTIMIZE TABLE product_local FINAL")
    assert [len(snapshot(db, "product_local", 21)) for db in (left, right)] == [3, 3]
    assert repair(left, right, 21) == (0, 0)
    assert totals(left) == (17, 17)
    print("PASS after physical merge: rows 5/5 -> 3/3, retry=0/0, stock=17, deletion preserved")
