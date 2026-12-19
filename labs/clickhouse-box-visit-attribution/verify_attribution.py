import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import signal
import sys

from verify_server import main, terminate


SQL = Path(__file__).with_name("attribution.sql").read_text(encoding="utf-8")
HOUR = 3_600_000
HALFHOUR = HOUR // 2
DAY = HOUR * 24
START = int(datetime(2026, 12, 16, tzinfo=timezone(timedelta(hours=8))).timestamp()) * 1000


def insert(db, table, rows):
    db.query("INSERT INTO " + table + " FORMAT JSONEachRow\n"
             + "\n".join(json.dumps(row) for row in rows))


def run(db):
    db.query("""
        CREATE TABLE paid_boxes (id UInt64, shop_id UInt64, box_id UInt64,
           buyer_id UInt64, paid_ms Int64, cents UInt64)
        ENGINE=MergeTree ORDER BY (shop_id,paid_ms,id)
    """)
    db.query("""
        CREATE TABLE box_views (shop_id UInt64, box_id UInt64, buyer_id UInt64,
           view_ms Int64, action String, entry String)
        ENGINE=MergeTree ORDER BY (shop_id,box_id,buyer_id,view_ms)
    """)
    payments = [
        (101, 1, 10, 41, 1000, 100),      # preceding day close, cross-day link
        (102, 1, 10, 42, HOUR, 200),      # exact millisecond plus an older view
        (103, 1, 10, 43, HOUR, 300),      # just outside half-hour
        (104, 1, 10, 44, HOUR, 400),      # other box, other shop, wrong type
        (105, 1, 10, 0, HOUR, 500),       # unidentified payment is not guest match
        (106, 1, 10, 46, HOUR, 600),      # same latest timestamp, conflicting entries
        (107, 1, 10, 47, HOUR, 700),      # exactly half-hour included
        (108, 1, 10, 48, HOUR, 800),      # newer view is after payment; earlier wins
        (109, 1, 10, 49, DAY, 900),       # next day boundary excluded
    ]
    insert(db, "paid_boxes", [
        dict(id=i, shop_id=s, box_id=b, buyer_id=u, paid_ms=START+t, cents=c)
        for i, s, b, u, t, c in payments
    ])
    views = [
        (1, 10, 41, -3000, "detail", "home"),
        (1, 10, 41, -1000, "detail", "search"),
        (1, 10, 41, -1000, "detail", "search"),
        (1, 10, 42, HOUR-10, "detail", "search"),
        (1, 10, 42, HOUR, "detail", "home"),
        (1, 10, 43, HOUR-HALFHOUR-1, "detail", "home"),
        (1, 11, 44, HOUR-100, "detail", "search"),
        (2, 10, 44, HOUR-50, "detail", "search"),
        (1, 10, 44, HOUR-20, "banner", "search"),
        (1, 10, 0, HOUR-20, "detail", "search"),
        (1, 10, 46, HOUR-100, "detail", "search"),
        (1, 10, 46, HOUR-100, "detail", "home"),
        (1, 10, 47, HOUR-HALFHOUR, "detail", "home"),
        (1, 10, 48, HOUR-100, "detail", "home"),
        (1, 10, 48, HOUR+1, "detail", "search"),
    ]
    insert(db, "box_views", [
        dict(shop_id=s, box_id=b, buyer_id=u, view_ms=START+t, action=a, entry=e)
        for s, b, u, t, a, e in views
    ])
    # Joining every earlier click to an order causes erroneous repeat revenue.
    naive = db.query("""
        SELECT count(), sum(p.cents) FROM paid_boxes p
        INNER JOIN box_views v ON p.shop_id=v.shop_id AND p.box_id=v.box_id
           AND p.buyer_id=v.buyer_id
        WHERE p.id=101 AND v.action='detail' AND v.view_ms<p.paid_ms
    """, "TSVRaw").strip()
    assert naive == "3\t300", naive

    def evaluate():
        return [json.loads(s) for s in db.query(SQL, "JSONEachRow",
                 {"from_ms": START, "to_ms": START+DAY}).splitlines()]

    baseline = evaluate()
    expected = [
        (101, "attributed", "search", START-1000),
        (102, "same_millisecond", None, None),
        (103, "out_of_window", None, None),
        (104, "no_qualifying_view", None, None),
        (105, "identity_unknown", None, None),
        (106, "ambiguous_entry", None, None),
        (107, "attributed", "home", START+HOUR-HALFHOUR),
        (108, "attributed", "home", START+HOUR-100),
    ]
    assert [(r["order_id"],r["result"],r["credited_entry"],r["credited_view_ms"])
            for r in baseline] == expected, baseline
    assert sum(r["paid_cents"] for r in baseline) == 3600
    assert sum(r["paid_cents"] for r in baseline if r["result"] == "attributed") == 1600

    # A late, newer and still qualifying view can change an attribution on rerun.
    # It must not create a new paid order or change its amount; duplicate stays inert.
    new_view = dict(shop_id=1, box_id=10, buyer_id=41, view_ms=START+100,
                    action="detail", entry="home")
    insert(db, "box_views", [new_view])
    corrected = evaluate()
    assert corrected[0] == {**baseline[0], "credited_entry": "home", "credited_view_ms": START+100}
    assert corrected[1:] == baseline[1:]
    insert(db, "box_views", [new_view])
    assert evaluate() == corrected
    print(f"ClickHouse {db.query('SELECT version()').strip()}: naive order 101 counted 3 times and 300 cents; "
          "ASOF paid 8 / 3600 cents, attributed 3 / 1600 cents; "
          "late view moves attribution, duplicate changes nothing")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=run)
