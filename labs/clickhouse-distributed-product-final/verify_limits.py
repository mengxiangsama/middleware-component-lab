"""Run after the two-server merge fixture. All profile overrides are per client process."""
import subprocess

from publication import IncompleteStock, stock_for_publication
from verify_merge import report_stock
from verify_shards import reconcile

SHOP = 73
# The test supplies an independent expectation, not a second copy of query output.
INITIAL = {sku: (1, 1, "LIVE") for sku in range(1, 65)} | {65: (1, 0, "LIVE")}
CURRENT = INITIAL | {1: (2, 7, "LIVE"), 2: (2, None, "DELETED"), 3: (2, 3, "LIVE")}


def manifest(records):
    return [(SHOP, sku, version) for sku, (version, _, _) in records.items()]


def received(left):
    return left.query("SELECT batch, stock FROM report_receipts ORDER BY batch").splitlines()


def deliver(left, db, batch, entries, *, history=True):
    # In-memory sink only witnesses successful deliveries. This is not a production publisher.
    total = stock_for_publication(db, shop_id=SHOP, manifest=entries, history=history)
    left.query(f"INSERT INTO report_receipts VALUES ({batch}, {total})")


def blocked(left, db, entries, reason):
    try:
        deliver(left, db, 2, entries)
    except IncompleteStock as exc:
        assert reason in str(exc), exc
    else:
        raise AssertionError("incomplete stock was delivered")
    assert received(left) == ["1\t64"]


class OldPolicy:
    """Remove only the query's overflow safeguards to reproduce the earlier behavior."""

    def __init__(self, client):
        self.client = client

    def query(self, sql, format=None, params=None):
        prefix, marker, _ = sql.partition(",\n         read_overflow_mode =")
        assert marker, "control needs the overflow settings suffix"
        return self.client.query(prefix, format, params)


def check_limits(left, right):
    for db in (left, right):
        for table in ("plain_local", "product_local"):
            db.query("SYSTEM STOP MERGES " + table)
    left.query("CREATE TABLE report_receipts (batch UInt8, stock UInt64) ENGINE=Memory")
    # Separate parts matter: limits are checked on blocks, not after each individual row.
    for start in (1, 17, 33, 49):
        left.query(f"INSERT INTO plain_local SELECT {SHOP},number+{start},1,1,0 FROM numbers(16)")
    right.query("INSERT INTO plain_local VALUES (73,65,1,0,0)")
    deliver(left, left, 1, manifest(INITIAL))
    assert received(left) == ["1\t64"]
    right.query("INSERT INTO plain_local VALUES (73,1,2,7,0),(73,2,2,0,1),(73,3,2,3,0)")
    expected = manifest(CURRENT)
    for history in (False, True):
        assert reconcile(left, shop_id=SHOP, history=history) == CURRENT
    print("PASS baseline: 65 SKUs, batch 1=64, batch 2=71 including a deletion and a live zero")

    def limited(*settings):
        return type(left)(left.container, threads=1, options=("--max_block_size=1", *settings))

    approximate = limited("--max_rows_to_group_by=2", "--group_by_overflow_mode=any")
    old = OldPolicy(approximate)
    incomplete = reconcile(old, shop_id=SHOP, history=True)
    known, total, pending = report_stock(incomplete)
    assert 0 < len(incomplete) < len(CURRENT) and not pending and known == total and total != 71
    print(f"CONTROL any: query succeeded, SKUs={len(incomplete)}/65, total={total}, pending=0")
    blocked(left, old, expected, "coverage")
    blocked(left, left, manifest(INITIAL), "latest version")  # Same 65 identities, stale watermark.
    blocked(left, left, expected[:-1], "coverage")  # Omitting a live zero would not change the sum.
    blocked(left, left, [row for row in expected if row[1] != 2], "coverage")  # Missing tombstone.
    blocked(left, left, [], "empty")
    blocked(left, left, expected + [expected[0]], "duplicate")
    blocked(left, left, [(74, 1, 2)], "wrong shop")
    print("PASS manifest: partial, stale, missing zero/delete, empty, duplicate and wrong shop blocked")

    checks = [
        ("group", approximate, 158),
        ("read", limited("--max_rows_to_read=2", "--read_overflow_mode=break"), 158),
        ("leaf", limited("--max_rows_to_read_leaf=2", "--read_overflow_mode_leaf=break"), 158),
        ("sort", limited("--max_rows_to_sort=2", "--sort_overflow_mode=break"), 396),
        ("result", limited("--max_result_rows=2", "--result_overflow_mode=break"), 396),
    ]
    for history in (False, True):
        for name, db, code in checks:
            try:
                deliver(left, db, 2, expected, history=history)
            except subprocess.CalledProcessError as exc:
                assert f"Code: {code}." in exc.stderr, (name, exc.stderr)
            else:
                raise AssertionError(f"{name} limit was not enforced")
            assert received(left) == ["1\t64"]
        source = "history" if history else "projection"
        print(f"PASS {source}: group/read/leaf=158 sort/result=396, only batch 1 retained")

    # A bounded increase for this small fixture. Keep the same permissive client policy.
    recovered = limited("--max_rows_to_group_by=200", "--group_by_overflow_mode=any")
    for history in (False, True):
        assert reconcile(recovered, shop_id=SHOP, history=history) == CURRENT
    deliver(left, recovered, 2, expected)
    assert stock_for_publication(recovered, shop_id=SHOP, manifest=expected) == 71
    assert received(left) == ["1\t64", "2\t71"]
    print("PASS recovery: SKU 2 deleted, SKU 65 live zero, full reread=71, receipts=1:64,2:71")

    # Exact version coverage alone cannot certify the content of those versions.
    right.query("INSERT INTO plain_local VALUES (73,1,2,7,1)")
    assert reconcile(left, shop_id=SHOP, history=True)[1] == (2, None, "CONFLICT")
    try:
        deliver(left, left, 3, expected)
    except IncompleteStock as exc:
        assert "conflicting" in str(exc)
    else:
        raise AssertionError("same-version deletion conflict reached publication")
    assert received(left) == ["1\t64", "2\t71"]
    left.query("INSERT INTO plain_local VALUES (74,1,1,0,0),(74,2,4,9,1)")
    zero = [(74, 1, 1), (74, 2, 4)]
    assert stock_for_publication(left, shop_id=74, manifest=zero) == 0
    try:
        stock_for_publication(left, shop_id=74, manifest=zero, history=None)
    except ValueError as exc:
        assert "history" in str(exc)
    else:
        raise AssertionError("ambiguous source silently switched to the projection")
    print("PASS same-version deletion conflict blocked, confirmed live zero + deleted=0")
