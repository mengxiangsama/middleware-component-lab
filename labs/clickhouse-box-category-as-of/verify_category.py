"""Run synthetic category histories on a real, pinned ClickHouse server."""
import json
from pathlib import Path
import signal
import sys
from urllib.error import HTTPError

from verify_server import main, terminate

HERE = Path(__file__).resolve().parent
SETUP = (HERE / "setup.sql").read_text()
CLASSIFY = (HERE / "classify.sql").read_text().strip()
CURRENT = (HERE / "current.sql").read_text().strip()
SETTINGS = "SETTINGS join_use_nulls = 0"
assert CLASSIFY.endswith(SETTINGS)
CORE = CLASSIFY.removesuffix(SETTINGS)
TOTAL = f"""
SELECT count() AS orders, sum(paid_cent) AS all_cent,
       sumIf(paid_cent, bucket = 'type_2') AS known_type_2,
       sumIf(paid_cent, bucket = 'other') AS known_other,
       sumIf(paid_cent, bucket = 'missing') AS missing,
       sumIf(paid_cent, bucket = 'conflict') AS conflict
FROM ({CORE})
{SETTINGS}
"""
# Negative control: filtering by type first and then using only the start date
# resurrects an expired type-2 version. Not a recommendation for ASOF JOIN.
EARLY_TYPE = """
SELECT sumIf(o.paid_cent, h.present = 1) AS old_type_resurrected
FROM category_orders AS o
ASOF LEFT JOIN (
    SELECT shop_id, product_id, valid_from_ms, toUInt8(1) AS present
    FROM catalog_history WHERE display_type = 2
) AS h ON o.shop_id = h.shop_id AND o.product_id = h.product_id AND o.created_ms >= h.valid_from_ms
WHERE o.shop_id = {shop_id:String}
      AND o.created_ms >= {start_ms:UInt64} AND o.created_ms < {end_ms:UInt64}
SETTINGS join_use_nulls = 0
"""


def rows(db, sql):
    try:
        params = {"shop_id": "demo", "start_ms": "1796889600000", "end_ms": "1797148800000"}
        return [json.loads(line) for line in db.query(sql, "JSONEachRow", params).splitlines()]
    except HTTPError as exc:
        raise RuntimeError(exc.read().decode(errors="replace")) from exc


def facts(db):
    result = rows(db, CLASSIFY)
    by_id = {r["order_id"]: (r["match_count"], r["type_at_order"], r["bucket"], r["paid_cent"]) for r in result}
    assert len(result) == len(by_id), result
    return by_id


def run(db):
    for stmt in filter(str.strip, SETUP.split(";")):
        db.query(stmt)
    ver = db.query("SELECT version()", "TSVRaw").strip()
    assert ver == "22.8.5.29", ver

    base = facts(db)
    expected = {
        "A-before": (1, 2, "type_2", 700),
        "A-boundary": (1, 3, "other", 500),
        "B-before": (1, 3, "other", 400),
        "B-after": (1, 2, "type_2", 200),
        "C-missing": (0, None, "missing", 300),
    }
    assert base == expected, base
    current, early = rows(db, CURRENT), rows(db, EARLY_TYPE)
    assert current == [{"current_type_2": 600}], current
    assert early == [{"old_type_resurrected": 1400}], early
    baseline = rows(db, TOTAL)
    assert baseline == [{"orders": 5, "all_cent": 2100, "known_type_2": 900,
                         "known_other": 900, "missing": 300, "conflict": 0}], baseline

    # Both rows are in the test input. Gap is after B's known valid end
    # and before a later retained version; an ASOF without an end guard would fill it.
    db.query("""INSERT INTO catalog_history VALUES
        ('demo',102,1797148800000,1797235200000,3),
        ('demo',101,1796976000000,1796976000100,2)""")
    db.query("INSERT INTO category_orders VALUES ('demo','B-gap',102,1797062400000,100)")
    revised = facts(db)
    assert revised == (expected | {
        "A-boundary": (2, None, "conflict", 500),
        "B-gap": (0, None, "missing", 100),
    }), revised
    after = rows(db, TOTAL)
    assert after == [{"orders": 6, "all_cent": 2200, "known_type_2": 900,
                      "known_other": 400, "missing": 400, "conflict": 500}], after

    print(f"ClickHouse {ver}: five orders; current FINAL type 2 = 600 cents")
    print("Unsafe early type filter + lower-bound-only ASOF = 1400 cents")
    print("Historical cents: known type 2=900, other=900, missing=300, total=2100")
    print("After adding gap/overlap: 6 orders; type 2=900, other=400, missing=400, conflict=500, total=2200")
    print("PASS: cutover, interval end, shop scope, missing history and no double counting")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=run)
