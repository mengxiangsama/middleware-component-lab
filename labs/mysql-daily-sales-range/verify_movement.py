"""Use isolated MySQL facts, not a payment-provider adapter."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import signal
import sys
from zoneinfo import ZoneInfo

import pymysql

from verify import interrupt, main


HERE = Path(__file__).parent
ZONE = ZoneInfo("Asia/Shanghai")
ORIGIN = datetime(1970, 1, 1, tzinfo=timezone.utc)


def millis(value):
    dt = value.astimezone(timezone.utc) - ORIGIN
    return (dt.days * 86400 + dt.seconds) * 1000 + dt.microseconds // 1000


def at(day, hour=0, minute=0, second=0, micros=0):
    return millis(datetime.combine(day, time(hour, minute, second, micros), ZONE))


def store_fact(c, *, source=b"main", kind="CAPTURE", ref, order, state="SUCCESS", effective, cents, seen):
    """Load a once-verified identity. Later observation timestamp isn't the effect time."""
    try:
        c.execute("INSERT INTO money_movement VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                  (source, kind, ref, order, state, effective, cents, seen))
        return "NEW"
    except pymysql.IntegrityError as error:
        if error.args[0] != 1062:
            raise
    c.execute("SELECT order_ref,result_state,effective_utc_ms,amount_cent FROM money_movement "
              "WHERE source_scope=%s AND movement_kind=%s AND fact_ref=%s", (source, kind, ref))
    return "DUPLICATE" if c.fetchone() == (order, state, effective, cents) else "CONFLICT"


def daily(c, source, start, end):
    c.execute((HERE / "movement.sql").read_text(), (source, start, end))
    return {d.isoformat(): tuple(map(int, values)) for d, *values in c.fetchall()}


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("SELECT VERSION()")
        print("MySQL", c.fetchone()[0], flush=True)
        c.execute("CREATE DATABASE lab_movement")
        c.execute("USE lab_movement")
        for sql in (HERE / "movement-schema.sql").read_text().split(";"):
            if sql.strip():
                c.execute(sql)
        nov30, dec1, dec2, dec3, dec4, dec5 = [date(2026, 11, 30)] + [
            date(2026, 12, day) for day in range(1, 6)]
        assert at(dec1) == 1796054400000 and at(dec2) == 1796140800000
        created = at(nov30, 23, 59, 57)
        captured = at(dec1, micros=1000)
        arrived = at(dec2, 9)
        refunded = at(dec3, 10)
        c.executemany("INSERT INTO order_intake VALUES (%s,%s,%s,%s)", [
            (b"main", b"order-a", created, 700), (b"main", b"unpaid", at(dec1, 12), 1100),
        ])
        cap = dict(ref=b"trade-a", order=b"order-a", effective=captured, cents=700)
        assert store_fact(c, **cap, seen=arrived) == "NEW"
        assert store_fact(c, **cap, seen=arrived + 15_000) == "DUPLICATE"
        assert store_fact(c, **dict(cap, effective=arrived), seen=arrived) == "CONFLICT"
        refund = dict(kind="REFUND", ref=b"refund-a", order=b"order-a", effective=refunded, cents=300)
        assert store_fact(c, **refund, seen=refunded) == "NEW"
        assert store_fact(c, **refund, seen=refunded + 75_000) == "DUPLICATE"
        assert store_fact(c, kind="REFUND", ref=b"refund-b", order=b"order-a",
                          effective=at(dec4, 10), cents=200, seen=at(dec4, 11)) == "NEW"
        assert store_fact(c, kind="REFUND", ref=b"refund-pending", order=b"order-a",
                          state="PENDING", effective=None, cents=100, seen=at(dec4, 12)) == "NEW"
        assert store_fact(c, ref=b"no-time", order=b"other",
                          effective=None, cents=500, seen=arrived) == "NEW"
        c.execute("SELECT created_utc_ms,order_cent FROM order_intake "
                  "WHERE source_scope='main' AND order_ref='order-a'")
        assert c.fetchone() == (created, 700)
        c.execute("SELECT effective_utc_ms,first_observed_utc_ms FROM money_movement "
                  "WHERE source_scope='main' AND movement_kind='CAPTURE' AND fact_ref='trade-a'")
        assert c.fetchone() == (captured, arrived)

        expected = {"2026-12-01": (1, 700, 0, 0), "2026-12-03": (0, 0, 1, 300),
                    "2026-12-04": (0, 0, 1, 200)}
        for zone in ("+00:00", "+08:00"):
            c.execute("SET SESSION time_zone=%s", (zone,))
            assert daily(c, b"main", at(nov30), at(dec5)) == expected
        c.execute((HERE / "movement-reconcile.sql").read_text(), (b"main",))
        assert c.fetchall() == (("CAPTURE", 1, 500),)
        assert daily(c, b"main", at(dec1) // 1000, at(dec2) // 1000) == {}
        print("order Nov 30; gross Dec 1 = 700 once; observation Dec 2; refund Dec 3 = 300, Dec 4 = 200")
        print("missing effective time: 500 unallocated; unpaid and pending refund not counted")

        for ref, when, cents in ((b"earlier", at(dec1)-1, 999), (b"trade-a", at(dec1), 101),
                                 (b"last", at(dec2)-1, 102), (b"next", at(dec2), 103)):
            assert store_fact(c, source=b"boundary", ref=ref, order=ref, effective=when,
                              cents=cents, seen=when) == "NEW"
        assert daily(c, b"boundary", at(dec1), at(dec1 + timedelta(days=1))) == {
            "2026-12-01": (2, 203, 0, 0)}
        assert daily(c, b"boundary", at(dec2), at(dec3)) == {"2026-12-02": (1, 103, 0, 0)}
        print("millisecond half-open range includes zero and last millisecond; rejects next midnight")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    main(*(Path(arg) for arg in sys.argv[1:]), exercise=exercise)
