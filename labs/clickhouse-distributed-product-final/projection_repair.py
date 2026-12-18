"""One fenced writer, two fixed shards, complete immutable input at a verified cutoff."""
from pathlib import Path
from typing import NamedTuple

from verify_shards import reconcile, rows

LOCAL = Path(__file__).with_name("latest_local.sql").read_text()
MAX_KEYS = 500  # per table, per shard. The SQL returns at most 2 * MAX_KEYS + 1.


class UnsafeRepair(RuntimeError):
    """Stop publication and investigate. Never pick a winner arbitrarily."""


class Audit(NamedTuple):
    sources: tuple
    missing: tuple  # per-shard tuples of (sku_id, event_version, stock, deleted)


def local_state(db, shop_id):
    tables = {"source": {}, "target": {}}
    for row in rows(db, LOCAL, shop_id=shop_id, row_cap=2 * MAX_KEYS + 1):
        side = row["origin"]
        table = tables[side]
        sku, version = row["sku_id"], row["event_version"]
        variants = row["payloads"]
        if len(variants) != 1:
            raise UnsafeRepair(f"{side} conflict on SKU {sku}")
        stock, deleted = variants[0]
        if any(type(n) is not int or n < 0 for n in (sku, version, stock, deleted)):
            raise UnsafeRepair("expected unsigned numeric fields, disable JSON integer quoting")
        if deleted not in (0, 1):
            raise UnsafeRepair(f"{side} invalid deletion flag on SKU {sku}")
        if sku in table or len(table) >= MAX_KEYS:
            raise UnsafeRepair("duplicate key or shop exceeds repair limit")
        table[sku] = (version, stock, deleted)
    return tables["source"], tables["target"]


def audit(left, right, shop_id):
    """Dry run. Compare full local payloads, even when global totals agree."""
    if type(shop_id) is not int or not 0 <= shop_id < 2**64:
        raise ValueError("shop_id must be UInt64")
    if left.query("SELECT serverUUID()").strip() == right.query("SELECT serverUUID()").strip():
        raise UnsafeRepair("two distinct shards required")
    sources, missing = [], []
    for db in (left, right):
        source, target = local_state(db, shop_id)
        for sku, value in target.items():
            if sku not in source or value[0] > source[sku][0]:
                raise UnsafeRepair(f"orphan or newer target on SKU {sku}")
            if value[0] == source[sku][0] and value != source[sku]:
                raise UnsafeRepair(f"same version but different payload on SKU {sku}")
        sources.append(source)
        missing.append(tuple((sku, *value) for sku, value in sorted(source.items())
                             if target.get(sku) != value))
    a, b = sources
    if not (a or b):
        raise UnsafeRepair("empty source: verify coverage first")
    for sku in a.keys() & b.keys():
        if a[sku][0] == b[sku][0] and a[sku] != b[sku]:
            raise UnsafeRepair(f"cross-shard conflict on SKU {sku}")
    return Audit(tuple(sources), tuple(missing))


def repair(left, right, shop_id):
    """Recompute on every attempt. A failed second insert does not undo the first."""
    before = audit(left, right, shop_id)
    for db, batch in zip((left, right), before.missing):
        if not batch:
            continue
        # All fields come from unsigned columns, never interpolate request text.
        values = ",".join(str((shop_id, *item)) for item in batch)
        db.query("INSERT INTO product_local "
                 "(shop_id,sku_id,event_version,stock,deleted) VALUES " + values)
    after = audit(left, right, shop_id)
    if before.sources != after.sources or any(after.missing):
        raise UnsafeRepair("input changed or projection still incomplete")
    expected = {}
    for source in after.sources:
        for sku, (version, stock, deleted) in source.items():
            if sku not in expected or version > expected[sku][0]:
                expected[sku] = (version, None if deleted else stock, "DELETED" if deleted else "LIVE")
    if (reconcile(left, shop_id=shop_id, history=True) != expected
            or reconcile(left, shop_id=shop_id) != expected):
        raise UnsafeRepair("distributed reads disagree with local sources")
    return tuple(map(len, before.missing))
