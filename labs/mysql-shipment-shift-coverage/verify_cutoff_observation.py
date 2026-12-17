"""Fixtures use a live MySQL clock and separate observer and receipt transactions."""
from contextlib import closing
from datetime import timedelta
from pathlib import Path
import signal
import sys
import time

import pymysql

from cutoff_observation import evidence, observe
from verify import fixture, publish

HERE = Path(__file__).resolve().parent


def exercise(config, _data):
    sql = fixture.execute
    with closing(pymysql.connect(**config)) as admin:
        sql(admin, "CREATE DATABASE cutoff_lab")
    cfg = dict(config, database="cutoff_lab")
    with (closing(pymysql.connect(**cfg)) as audit, closing(pymysql.connect(**cfg)) as writer,
            closing(pymysql.connect(**cfg)) as reader):
        for filename in ("schema.sql", "cutoff-observation.sql"):
            for stmt in filter(str.strip, (HERE / filename).read_text().split(";")):
                sql(audit, stmt)
        audit.begin()
        try:
            observe(audit, b"old-snapshot", "east", None, 1)
        except ValueError as exc:
            assert "autocommit" in str(exc)
        else:
            raise AssertionError("active transaction was accepted")
        finally:
            audit.rollback()
        now, = sql(audit, "SELECT UTC_TIMESTAMP(6)")[0]
        due = now + timedelta(seconds=4)
        start = now - timedelta(hours=1)
        for wh in ("east", "west", "no-early", "straddles"):
            sql(audit, "INSERT INTO shift_plan VALUES (%s,%s,%s,1)", (wh, start, due))

        def take(name, wh, **kwargs):
            return observe(audit, name, wh, start, 1, **kwargs)

        def save(db, wh, value):
            with db.cursor() as cur:
                return publish(cur, (wh, start, 1), value)

        def wait_past():
            deadline = time.monotonic() + 8
            while sql(reader, "SELECT UTC_TIMESTAMP(6)")[0][0] <= due:
                assert time.monotonic() < deadline
                time.sleep(0.015)

        assert save(reader, "west", 0) == "created"
        assert save(reader, "straddles", 2) == "created"
        west = take(b"west-before", "west")
        assert west[-1] == 0 and evidence([west]) == "VISIBLE_BY_DUE"
        east_pre = take(b"east-before", "east")
        assert east_pre[2] < due and evidence([east_pre]) == "INDETERMINATE"
        # Insert is executed before the deadline, but the transaction remains open.
        writer.begin()
        assert save(writer, "east", 7) == "created"
        assert sql(writer, "SELECT UTC_TIMESTAMP(6)")[0][0] < due
        # Neither a SELECT starting before the deadline nor an application timestamp
        # is sufficient if we cannot bound the visible observation strictly to one side.
        straddle = take(b"straddles", "straddles", after_select=wait_past)
        assert straddle[1] < due < straddle[2] and straddle[3] == 2
        assert evidence([straddle]) == "INDETERMINATE"
        east = take(b"east-after", "east")
        assert east[-1] is None and evidence([east_pre, east]) == "MISSING_AT_DUE"
        assert not sql(reader, "SELECT 1 FROM shift_receipt WHERE warehouse='east'")
        writer.commit()
        east_backfill = take(b"east-backfill", "east")
        assert east_backfill[-1] == 7
        assert take(b"east-after", "east") == east
        assert evidence([east_backfill, east_pre, east]) == "MISSING_AT_DUE"
        # First observation only after completion cannot certify the deadline.
        assert save(reader, "no-early", 0) == "created"
        late_visible = take(b"only-after", "no-early")
        assert late_visible[-1] == 0 and evidence([late_visible]) == "INDETERMINATE"

        try:
            take(b"east-after", "west")
        except ValueError:
            pass
        else:
            raise AssertionError("request reused for another shift")
        def fail():
            raise RuntimeError("read interrupted")

        try:
            take(b"failed", "east", after_select=fail)
        except RuntimeError:
            pass
        else:
            raise AssertionError("failure unexpectedly persisted")
        assert not sql(reader, "SELECT 1 FROM shift_observation WHERE request_id='failed'")
        assert not sql(reader, "SELECT 1 FROM shift_observation WHERE warehouse='unknown'")
        assert evidence([]) == "INDETERMINATE"
        print("West: true zero visible before due. East: SQL inserted before due but invisible after due, later current=7; audit remains missed.")
        print("First seen after due, straddled capture, and no observation do not prove timely delivery.")
        print("MySQL", sql(audit, "SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture.interrupt)
    fixture.main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
