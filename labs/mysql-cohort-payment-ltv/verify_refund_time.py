"""Both net LTV reports must expose a visible refund preceding its payment."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main
from verify_cumulative_net import SQL as CURVE
from verify_net import SQL as FIRST, create_tables

AUDIT = Path(__file__).with_name("refund-conflicts.sql").read_text()
EARLY = "2026-12-04 00:00:00"
MID = "2026-12-05 00:00:00"
LATE = "2026-12-06 00:00:00"


def exercise(cfg, data):
    with closing(pymysql.connect(**cfg)) as reader, reader.cursor() as cur:
        cur.execute("SELECT VERSION(),@@datadir,@@transaction_isolation")
        version, directory, isolation = cur.fetchone()
        assert version == "8.0.46" and Path(directory) == data and isolation == "REPEATABLE-READ"
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1] and reader.get_autocommit()
        cur.execute("CREATE DATABASE ltv_time")
        reader.select_db("ltv_time")
        create_tables(cur)
        cur.execute("""INSERT INTO registrations VALUES
            (1,'2026-11-30 16:00:00'),(2,'2026-12-01 00:00:00'),(3,'2026-12-01 16:00:00')""")
        cur.execute("""INSERT INTO captured_purchase VALUES
            ('mall',7,1,'2026-12-01 01:00:00.001',100),
            ('draw',7,1,'2026-12-01 16:00:00.001',200),
            ('draw',9,1,'2026-12-02 16:00:00',500),
            ('mall',8,3,'2026-12-01 17:00:00',700),
            ('mall',9,1,'2026-12-03 16:00:00',800)""")
        cur.executemany("INSERT INTO coverage VALUES (%s,%s)", [
            (day, stream) for day in ("2026-12-01", "2026-12-02", "2026-12-03")
            for stream in ("mall", "draw")
        ])
        # Same payment and refund numbers across two sources. Only one buyer in a cohort of two.
        cur.execute("""INSERT INTO confirmed_refund VALUES
            ('mall',1,7,'2026-12-01 01:00:00','2026-12-04 00:00:00',1),
            ('draw',1,7,'2026-12-01 16:00:00','2026-12-05 00:00:00',5),
            ('draw',2,7,'2026-12-01 18:00:00','2026-12-01 18:00:00',25),
            ('mall',3,8,'2026-12-01 16:59:59','2026-12-02 01:00:00',2),
            ('mall',4,9,'2026-12-03 15:59:59','2026-12-03 17:00:00',3)""")
        cur.executemany("INSERT INTO refund_seal VALUES (%s,%s)", [
            (cutoff, stream) for cutoff in (EARLY, MID, LATE) for stream in ("mall", "draw")
            if (cutoff, stream) != (MID, "draw")
        ])

        def query(sql, cutoff, last=2):
            cur.execute(sql, dict(cohort_day="2026-12-01", as_of_utc=cutoff, last_day=last))
            return cur.fetchall()

        def conflicts(cutoff, last=2):
            rows = query(AUDIT, cutoff, last)
            for _, _, _, paid, confirmed, known, _, _, _, timing, over in rows:
                assert (timing, over) == (1, 0)
                assert (paid - confirmed).total_seconds() == .001 and confirmed <= known
            return [row[:3] for row in rows]

        def check(cutoff, nets, unavailable="CHECK_REFUND"):
            first, = query(FIRST, cutoff)
            curve = query(CURVE, cutoff)
            expected = tuple(
                (i, 2, gross, "READY" if net is not None else unavailable, net,
                 Decimal(net) / 2 if net is not None else None)
                for i, (gross, net) in enumerate(zip((100, 300, 800), nets, strict=True))
            )
            assert first == curve[0][1:] == expected[0][1:], (first, curve[0], expected[0])
            assert curve == expected, (curve, expected)

        check(EARLY, (100, 275, 775))
        assert not conflicts(EARLY)
        check(MID, (None, None, None), "PENDING")
        cur.execute("INSERT INTO refund_seal VALUES (%s,'draw')", (MID,))
        assert conflicts(MID) == [("mall", 7, 1)]
        check(MID, (None, None, None))
        print("PASS cutoff equality excluded; missing seal PENDING; D0 -1ms blocks D0..D2, gross=100/300/800")
        assert conflicts(LATE, 0) == [("mall", 7, 1)]
        assert conflicts(LATE) == [("mall", 7, 1), ("draw", 7, 1)]
        check(LATE, (None, None, None))

        # Model independently reviewed source corrections. Never derive the fix from a time delta.
        with closing(pymysql.connect(**cfg, database="ltv_time")) as writer, writer.cursor() as fix:
            def reviewed(stream, stamp):
                writer.begin()
                fix.execute("""UPDATE confirmed_refund SET confirmed_utc=%s
                               WHERE stream=%s AND refund_id=1 AND original_event_id=7""",
                            (stamp, stream))
                assert fix.rowcount == 1

            reviewed("mall", "2026-12-01 01:00:00.001")
            check(MID, (None, None, None))
            writer.rollback()
            check(MID, (None, None, None))
            reviewed("mall", "2026-12-01 01:00:00.001")
            writer.commit()
            check(MID, (99, 274, 774))
            assert not conflicts(MID)
            print("PASS uncommitted and rolled-back correction invisible; exact payment time allowed, D0 net=99")

            check(LATE, (99, None, None))
            assert conflicts(LATE) == [("draw", 7, 1)] and not conflicts(LATE, 0)
            print("PASS mixed draw refunds 5+25 below 200: D0 READY, D1/D2 CHECK_REFUND")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            try:
                check(LATE, (99, None, None))
                reviewed("draw", "2026-12-01 16:00:00.002")
                writer.commit()
                assert conflicts(LATE) == [("draw", 7, 1)]
                check(LATE, (99, None, None))
            finally:
                reader.rollback()
            print("PASS same snapshot: D1 conflict and drill-down agree across correction commit")

        for _ in range(2):
            check(LATE, (99, 269, 769))
            assert not conflicts(LATE)
        check(EARLY, (100, 275, 775))
        print("PASS corrected net=99/269/769; 2 members, LTV=49.50/134.50/384.50; replay unchanged")
        # No timestamp error now. A later refund takes the total over the original amount.
        next_cutoff = "2026-12-07 00:00:00"
        cur.execute("""INSERT INTO confirmed_refund VALUES
            ('draw',3,7,'2026-12-06 00:00:00','2026-12-06 00:00:00',171)""")
        cur.executemany("INSERT INTO refund_seal VALUES (%s,%s)",
                        [(next_cutoff, stream) for stream in ("mall", "draw")])
        check(LATE, (99, 269, 769))
        check(next_cutoff, (99, None, None))
        rows = query(AUDIT, next_cutoff)
        assert [(row[:3], row[6:]) for row in rows] == [
            (("draw", 7, key), (cents, 200, 201, 0, 1))
            for key, cents in ((1, 5), (2, 25), (3, 171))
        ]
        print("PASS over-refund only: draw/7 has 5+25+171=201 > 200, three details, D0 unchanged")
        print("MySQL", version)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
