"""A replacing projection cannot serve as the only evidence for version ties."""
from pathlib import Path

from verify_shards import reconcile, rows


def report_stock(records):
    """Use only after confirming coverage of the requested shop and source watermark."""
    known = 0
    pending = {}
    for sku, (_, stock, state) in records.items():
        if state == "LIVE" and stock is not None:
            known += stock
        elif state != "DELETED":
            pending[sku] = state
    return known, None if pending else known, pending


def local_count(db, table):
    return rows(db, f"SELECT count() AS n FROM {table} WHERE shop_id=8")[0]["n"]


def check_merge(left, right):
    mv, distributed = (s for s in Path(__file__).with_name("history.sql").read_text().split(";")
                       if s.strip())
    for db in (left, right):
        db.query(mv)
    left.query(distributed)
    # local.sql already stops product_local merges. Freeze both local inputs for the control.
    left.query("SYSTEM STOP MERGES plain_local")
    left.query("INSERT INTO plain_local VALUES "
               "(8,501,7,11,0),(8,502,9,4,0),(8,503,1,3,0),(8,504,5,1,2)")
    left.query("INSERT INTO plain_local VALUES "
               "(8,501,7,11,1),(8,502,9,6,0),(8,503,1,3,0),(8,504,5,1,2)")
    right.query("INSERT INTO plain_local VALUES "
                "(8,501,6,17,0),(8,502,8,2,0),(8,505,1,4,0),(9,503,99,900,0)")

    expected = {501: (7, None, "CONFLICT"), 502: (9, None, "CONFLICT"),
                503: (1, 3, "LIVE"), 504: (5, None, "INVALID"), 505: (1, 4, "LIVE")}
    audit = reconcile(left, shop_id=8, history=True)
    assert audit == reconcile(left, shop_id=8) == expected
    blocked = (7, None, {501: "CONFLICT", 502: "CONFLICT", 504: "INVALID"})
    assert report_stock(audit) == blocked
    assert local_count(left, "product_local") == local_count(left, "plain_local") == 8
    print("PASS before merge: delete tie=CONFLICT, stock tie=CONFLICT, deleted=2 INVALID, known stock=7, total=NULL")

    # Force physical merges only on the disposable fixture. No SELECT FINAL in this proof.
    for table in ("product_local", "plain_local"):
        left.query(f"SYSTEM START MERGES {table}")
        left.query(f"OPTIMIZE TABLE {table} FINAL")
        info = rows(left, f"""SELECT count() AS n, min(level) AS merged
                             FROM system.parts WHERE active AND database=currentDatabase()
                             AND table='{table}'""")[0]
        assert info["n"] == 1 and info["merged"] > 0, info
    assert local_count(left, "product_local") == 4 and local_count(left, "plain_local") == 8
    lost = reconcile(left, shop_id=8)
    assert lost[501] in ((7, 11, "LIVE"), (7, None, "DELETED"))
    assert lost[502] in ((9, 4, "LIVE"), (9, 6, "LIVE"))
    audit = reconcile(left, shop_id=8, history=True)
    assert audit == expected and report_stock(audit) == blocked
    print("PASS after merge: left projection 8 -> 4, history 8 -> 8, conflicts 2 -> 0 vs 2 -> 2")

    # A new authoritative version, never an arbitrary tie-breaker. Simulate a retried batch.
    correction = ("INSERT INTO products_history SETTINGS insert_distributed_sync=1 VALUES "
                  "(8,501,8,0,1),(8,502,10,2,0),(8,504,6,1,0)")
    resolved = expected | {501: (8, None, "DELETED"), 502: (10, 2, "LIVE"), 504: (6, 1, "LIVE")}
    stale = "INSERT INTO plain_local VALUES (8,501,7,11,0)"
    for db, sql in ((left, correction), (left, correction), (right, stale)):
        db.query(sql)
        audit = reconcile(left, shop_id=8, history=True)
        assert audit == reconcile(left, shop_id=8) == resolved
        assert report_stock(audit) == (10, 10, {})
    assert rows(left, """SELECT uniqExact(tuple(stock, deleted)) AS variants FROM products_history
                         WHERE shop_id=8 AND sku_id=501 AND event_version=7""") == [{"variants": 2}]
    print("PASS correction replay + late v7: SKU 501 DELETED, 502=2, 503=3, 504=1, 505=4, total=10, old variants=2")
