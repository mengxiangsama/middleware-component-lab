"""Distributed reads split by SKU on two real ClickHouse nodes."""
from pathlib import Path
import signal
import sys

from verify_server import terminate
from verify_shards import REC, reserve_ports, rows, shard

SHOP = 1
RANGES = ((0, 200), (200, 400))
OLD = {101: (1, 7, "LIVE"), 202: (1, 5, "LIVE")}
NEW = {101: (2, 2, "LIVE"), 202: (2, 9, "LIVE")}
MIXED = {101: OLD[101], 202: NEW[202]}

BASE = (REC.replace("FROM products_stable", "FROM cutoff_distributed")
        .replace("WHERE shop_id = {shop_id:UInt64}", """WHERE shop_id = {shop_id:UInt64}
    AND sku_id >= {lo:UInt64} AND sku_id < {hi:UInt64}"""))
PINNED = BASE.replace("AND sku_id >= ", "AND batch_seq <= {seq:UInt64} AND sku_id >= ")


def segment(db, bounds, seq=None):
    sql = BASE if seq is None else PINNED
    params = {} if seq is None else {"seq": seq}
    fetched = rows(db, sql, shop_id=SHOP, lo=bounds[0], hi=bounds[1], **params)
    if any(r["shop_id"] != SHOP or not bounds[0] <= r["sku_id"] < bounds[1]
           for r in fetched):
        raise ValueError("row outside requested range")
    index = {r["sku_id"]: (r["chosen_version"], r["live_stock"], r["state"]) for r in fetched}
    if len(index) != len(fetched):
        raise ValueError("duplicate result")
    return index


def candidate(db, seq, manifest, mid_scan=lambda: None):
    # The caller supplies a fixed source-approved sequence and complete manifest.
    # Neither is inferred from a shard's max visible sequence.
    if any(not any(lo <= sku < hi for lo, hi in RANGES) for sku in manifest):
        raise ValueError("manifest key outside covered ranges")
    draft = {}
    for number, bounds in enumerate(RANGES):
        observed = segment(db, bounds, seq)
        expected = {k: v for k, v in manifest.items() if bounds[0] <= k < bounds[1]}
        if observed != expected or any(v[2] not in ("LIVE", "DELETED") for v in observed.values()):
            raise ValueError(f"range {bounds} differs from approved manifest")
        draft.update(observed)
        if number == 0:
            mid_scan()
    return draft


def total(data):
    return sum(v[1] for v in data.values() if v[2] == "LIVE")


def run(left, right):
    for db in (left, right):
        db.query("""CREATE TABLE cutoff_history (
            shop_id UInt64, sku_id UInt64, event_version UInt64,
            stock UInt32, deleted UInt8, batch_seq UInt64
        ) ENGINE=MergeTree ORDER BY (shop_id,sku_id,batch_seq,event_version)""")
    left.query("""CREATE TABLE cutoff_distributed AS cutoff_history
                  ENGINE=Distributed('fixture','default','cutoff_history',sku_id)""")
    left.query("INSERT INTO cutoff_history VALUES (1,101,1,7,0,10)")
    right.query("INSERT INTO cutoff_history VALUES (1,202,1,5,0,10)")

    published = candidate(left, 10, OLD)
    assert published == OLD and total(published) == 12
    first_live = segment(left, RANGES[0])

    def advance():
        # Deliberately put the new versions on the opposite shards.
        right.query("INSERT INTO cutoff_history VALUES (1,101,2,2,0,11)")
        try:
            candidate(left, 11, NEW)
        except ValueError as exc:
            assert "differs from approved manifest" in str(exc)
        else:
            raise AssertionError("incomplete batch accepted")
        assert total(published) == 12
        left.query("INSERT INTO cutoff_history VALUES (1,202,2,9,0,11),(1,202,2,9,0,11)")

    # Same actual insert interleaves between the pinned segments.
    stable = candidate(left, 10, OLD, advance)
    mixed = first_live | segment(left, RANGES[1])
    assert mixed == MIXED and total(mixed) == 16
    assert stable == OLD and total(stable) == 12
    published = candidate(left, 11, NEW)
    assert published == NEW and total(published) == 11
    print("two real shards: unpinned mixed=16; cut 10=12; incomplete cut 11 refused; completed cut 11=11")

    # Explicit negative control: source promised no changing rows at an approved
    # cutoff. A late conflicting payload violates that promise and is rejected.
    right.query("INSERT INTO cutoff_history VALUES (1,202,2,10,0,11)")
    assert segment(left, RANGES[1], 11)[202] == (2, None, "CONFLICT")
    try:
        candidate(left, 11, NEW)
    except ValueError as exc:
        assert "differs from approved manifest" in str(exc)
    else:
        raise AssertionError("conflicting same version accepted")
    assert published == NEW and total(published) == 11
    print("late conflicting same version blocked; prior published result remains 11")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, terminate)
    binary, root = (Path(p).resolve() for p in sys.argv[1:])
    h1, h2, t1, t2 = reserve_ports(4)
    with shard(binary, root / "s1", h1, t1, (t1, t2)) as left:
        with shard(binary, root / "s2", h2, t2, (t1, t2)) as right:
            run(left, right)
