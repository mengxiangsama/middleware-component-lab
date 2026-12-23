"""Measure open missing-receipt streaks on a fixed planned-shift window."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import signal
import sys

import pymysql

from verify import fixture, publish

HERE = Path(__file__).resolve().parent
SQL = (HERE / "missing-runs.sql").read_text()
BASE = datetime(2026, 12, 15)


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("CREATE DATABASE shift_streaks")
        cur.execute("USE shift_streaks")
        for stmt in filter(str.strip, (HERE / "schema.sql").read_text().split(";")):
            cur.execute(stmt)

        def add(warehouse, day, due_day=None):
            start = BASE + timedelta(days=day)
            due = BASE + timedelta(days=day if due_day is None else due_day, hours=8)
            cur.execute("INSERT INTO shift_plan VALUES (%s,%s,%s,1)", (warehouse,start,due))

        def receipt(warehouse, day, count):
            return publish(cur, (warehouse,BASE + timedelta(days=day),1), count)

        def report(check_day):
            cur.execute(SQL, dict(window_start=BASE,window_end=BASE+timedelta(days=10),
                                  checked_at=BASE+timedelta(days=check_day,hours=8)))
            return {w: (total,longest,current) for w,total,longest,current in cur.fetchall()}

        # Day 4 is a rest day, not a missing shift and not a successful one.
        for day in (0,1,2,3,5,6,8):
            add("east", day)
        assert receipt("east",0,0) == "created" and receipt("east",3,0) == "created"
        add("west",5)
        assert receipt("west",5,4) == "created"
        add("no-due",8)
        # A later shift can be due while the previous one is still pending.
        add("extended",1)
        add("extended",2,8)
        add("extended",3)
        add("extended",5)
        # A streak also can span a rest day when no scheduled success breaks it.
        add("rest",3)
        add("rest",5)
        before = report(6)
        assert before == {"east":(4,2,2),"extended":(3,2,2),"rest":(2,2,2),"west":(0,0,0)}, before
        assert receipt("east",1,3) == "created"
        assert report(6)["east"] == (3,2,2)
        assert receipt("east",6,0) == "created"
        assert receipt("east",6,0) == "replay"
        assert report(6)["east"] == (2,1,0)
        # Due day 8 opens a new run. Previous missing rows do not leak into that tail.
        assert report(8)["east"] == (3,1,1)
        print("MySQL", fixture.execute(db,"SELECT VERSION()")[0][0])
        print("east missing/longest/tail: 4/2/2 -> old backfill 3/2/2 -> latest backfill 2/1/0")
        print("rest day does not split; pending middle shift splits; future/no-due stay out; next due tail=1")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions are required")
    signal.signal(signal.SIGTERM, fixture.interrupt)
    fixture.main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
