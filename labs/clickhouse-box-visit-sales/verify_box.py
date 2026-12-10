"""Real 22.8 server, separate synthetic visit/paid facts and coverage, no BI integration."""
import json
from pathlib import Path
import signal
import sys
from urllib.error import HTTPError

from verify_server import main, terminate

HERE = Path(__file__).resolve().parent
DAILY = (HERE / "daily.sql").read_text().strip()
SETTINGS = "SETTINGS join_use_nulls = 1"
assert DAILY.endswith(SETTINGS)
DAILY_CORE = DAILY.removesuffix(SETTINGS).rstrip()
START = "2026-12-08"
NEXT = "2026-12-09"
END = "2026-12-10"

FIXTURES = (
    """CREATE TABLE box_keys (channel String, box_id String, visit_key String, product_id UInt64)
       ENGINE = Memory""",
    """CREATE TABLE box_visits (event_id String, seen_at DateTime('UTC'), channel String, function_id UInt16,
                              visit_key Nullable(String)) ENGINE = Memory""",
    """CREATE TABLE box_payments (order_ref String, created_at DateTime('UTC'), paid_at Nullable(DateTime('UTC')),
        channel String, product_id UInt64, status String, paid_cent UInt64) ENGINE = Memory""",
    """CREATE TABLE box_visit_coverage (channel String, report_day Date, box_id String, complete UInt8)
       ENGINE = Memory""",
    """INSERT INTO box_keys VALUES ('demo-shop','A','a',1001),('demo-shop','B','b',1002),
       ('demo-shop','C','c',1003),('other-shop','A','a',1001)""",
    """INSERT INTO box_visit_coverage VALUES ('demo-shop','2026-12-08','A',1),
       ('demo-shop','2026-12-09','A',0),('demo-shop','2026-12-08','C',1),
       ('demo-shop','2026-12-09','C',1),('other-shop','2026-12-08','A',1)""",
    """INSERT INTO box_visits VALUES
       ('e1','2026-12-07 16:00:00','demo-shop',501,'a'),
       ('e1','2026-12-07 16:00:00','demo-shop',501,'a'),
       ('e2','2026-12-07 16:05:00','demo-shop',501,'a'),
       ('bad-key','2026-12-07 16:07:00','demo-shop',501,'retired'),
       ('no-key','2026-12-07 16:08:00','demo-shop',501,NULL),
       ('not-certified','2026-12-07 16:09:00','demo-shop',501,'b'),
       ('partial-next-day','2026-12-08 23:01:00','demo-shop',501,'a'),
       ('other-channel','2026-12-07 16:09:00','other-shop',501,'a'),
       ('other-channel-2','2026-12-07 16:10:00','other-shop',501,'a'),
       ('home','2026-12-07 16:09:00','demo-shop',701,'a'),
       ('before','2026-12-07 15:59:59','demo-shop',501,'a'),
       ('exclusive-end','2026-12-09 16:00:00','demo-shop',501,'a')""",
    """INSERT INTO box_payments VALUES
       ('pay-b','2026-12-07 17:00:00','2026-12-07 17:10:00','demo-shop',1002,'PAID',2000),
       ('pay-c','2026-12-07 17:00:00','2026-12-07 18:00:00','demo-shop',1003,'PAID',700),
       ('pay-a-later','2026-12-07 17:00:00','2026-12-08 16:00:00','demo-shop',1001,'PAID',900),
       ('other-order','2026-12-07 17:00:00','2026-12-07 17:10:00','other-shop',1001,'PAID',4500),
       ('other-order-2','2026-12-07 17:05:00','2026-12-07 17:11:00','other-shop',1001,'PAID',5400),
       ('not-paid','2026-12-07 17:00:00',NULL,'demo-shop',1001,'WAIT',8800),
       ('after','2026-12-09 15:59:00','2026-12-09 16:00:00','demo-shop',1001,'PAID',9999)""",
)

# Negative control for dimension mismatch, not a production dashboard query.
LEGACY = """
SELECT sum(pv) AS pv, sum(paid_cent) AS paid_cent
FROM (
    SELECT '' AS box_id, uniqExact(event_id) AS pv, toUInt64(0) AS paid_cent
    FROM box_visits WHERE channel = 'demo-shop' AND function_id = 501
      AND seen_at >= toDateTime('2026-12-07 16:00:00', 'UTC')
      AND seen_at < toDateTime('2026-12-08 16:00:00', 'UTC')
    UNION ALL
    SELECT b.box_id AS box_id, toUInt64(0) AS pv, sum(p.paid_cent) AS paid_cent
    FROM box_payments p INNER JOIN box_keys b ON p.channel = b.channel AND p.product_id = b.product_id
    WHERE p.status = 'PAID' AND p.channel = 'demo-shop'
      AND toDate(p.paid_at, 'Asia/Shanghai') = toDate('2026-12-08')
    GROUP BY b.box_id
)
WHERE box_id = 'B'
"""

DIAGNOSTIC = """
SELECT uniqExact(v.event_id) AS page_pv,
       uniqExactIf(v.event_id, isNull(b.box_id)) AS unattributed_pv
FROM box_visits v LEFT JOIN box_keys b ON v.channel = b.channel AND v.visit_key = b.visit_key
WHERE v.channel = 'demo-shop' AND v.function_id = 501
  AND v.seen_at >= toDateTime('2026-12-07 16:00:00', 'UTC')
  AND v.seen_at < toDateTime('2026-12-08 16:00:00', 'UTC')
SETTINGS join_use_nulls = 1
"""

RAW_JOIN = """
SELECT count() AS pv, sum(p.paid_cent) AS paid_cent
FROM box_visits v INNER JOIN box_keys b ON v.channel = b.channel AND v.visit_key = b.visit_key
INNER JOIN box_payments p ON b.channel = p.channel AND b.product_id = p.product_id
WHERE v.channel = 'other-shop' AND v.function_id = 501 AND p.status = 'PAID'
  AND toDate(v.seen_at, 'Asia/Shanghai') = toDate('2026-12-08')
  AND toDate(p.paid_at, 'Asia/Shanghai') = toDate('2026-12-08')
"""

PERIOD = f"""
SELECT box_id, countIf(visit_complete = 1) AS covered_days, count() AS expected_days,
       if(countIf(visit_complete = 1) = count(), sum(pv), NULL) AS pv,
       sum(paid_cent) AS paid_cent
FROM ({DAILY_CORE})
GROUP BY box_id
ORDER BY box_id
{SETTINGS}
"""


def rows(db, sql, **params):
    try:
        return [json.loads(row) for row in db.query(sql, "JSONEachRow", params).splitlines()]
    except HTTPError as exc:
        raise RuntimeError(exc.read().decode(errors="replace")) from exc


def run(db):
    for sql in FIXTURES:
        db.query(sql)
    assert db.query("SELECT version()", "TSVRaw").strip() == "22.8.5.29"
    params = {"start_day": START, "end_day": END, "channel": "demo-shop", "box_id": ""}
    wrong = rows(db, LEGACY)
    assert wrong == [{"pv": 0, "paid_cent": 2000}], wrong
    actual = rows(db, DAILY, **params)
    simple = [(r["report_day"], r["box_id"], r["visit_complete"], r["pv"], r["paid_cent"]) for r in actual]
    assert simple == [
        (START, "A", 1, 2, 0), (START, "B", 0, None, 2000), (START, "C", 1, 0, 700),
        (NEXT, "A", 0, None, 900), (NEXT, "B", 0, None, 0), (NEXT, "C", 1, 0, 0),
    ], simple
    assert rows(db, DAILY, **(params | {"box_id": "B", "end_day": NEXT})) == [actual[1]]
    assert rows(db, DAILY, **(params | {"box_id": "absent"})) == []
    assert rows(db, DAILY, **(params | {"box_id": "A", "channel": "other-shop", "end_day": NEXT})) == [
        {"report_day": START, "box_id": "A", "visit_complete": 1, "pv": 2, "paid_cent": 9900}
    ]
    raw_join = rows(db, RAW_JOIN)
    assert raw_join == [{"pv": 4, "paid_cent": 19800}], raw_join
    diagnostic = rows(db, DIAGNOSTIC)
    assert diagnostic == [{"page_pv": 5, "unattributed_pv": 2}], diagnostic
    period = rows(db, PERIOD, **params)
    assert [(r["box_id"], r["covered_days"], r["expected_days"], r["pv"], r["paid_cent"]) for r in period] == [
        ("A", 1, 2, None, 900), ("B", 0, 2, None, 2000), ("C", 2, 2, 0, 700)
    ], period
    print("ClickHouse 22.8.5.29: mixed-grain UNION filtered to B=", wrong, "; coverage-aware B=", actual[1])
    print("Day 1 (box, complete, PV, paid cents):", [r[1:] for r in simple[:3]], "; raw diagnostics", diagnostic)
    print("Raw fact join gives four rows and 19800 cents; scoped pre-aggregation gives two visits and 9900 cents")
    print("PASS: Beijing bounds and paid day, channel, unknown vs zero, distinct visits and range coverage", period)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=run)
