"""Recover a missed destination-edit wakeup from the authoritative shipment row."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from check import HERE, accept, prepare, replace_destination
from verify import execute as sql, interrupt, main

SCAN = (HERE / "sweep.sql").read_text()


def recover(db, *, page_size, max_pages, after=0):
    """Scan the current unstarted work, one bounded segment. Use cursors only to schedule scans."""
    outcomes = []
    if not 1 <= page_size <= 100 or not 1 <= max_pages <= 100:
        raise ValueError("invalid scan budget")
    for _ in range(max_pages):
        rows = sql(db, SCAN, (after, page_size))
        if not rows:
            return outcomes, 0
        for shipment, revision in rows:
            operation = f"s:{shipment}:r:{revision}".encode("ascii")
            outcomes.append((shipment, revision, prepare(db, shipment, revision, operation)))
        after = rows[-1][0]
        if len(rows) < page_size:
            return outcomes, 0
    return outcomes, after


def exercise(cfg, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**cfg)) as a, closing(pymysql.connect(**cfg)) as worker:
        assert sql(a, "SELECT VERSION()") == ((expected_version,),)
        assert sql(a, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(a, "CREATE DATABASE shipment_sweep")
        for db in (a,worker):
            sql(db, "USE shipment_sweep")
        for ddl in filter(str.strip, (HERE / "schema.sql").read_text().split(";")):
            sql(a, ddl)
        sql(a, "ALTER TABLE shipment ADD INDEX sweep_queue (state,shipment_id,revision)")
        sql(a, "INSERT INTO member_address VALUES (1,'A')")
        for shipment in (101,102,103):
            assert accept(a, shipment, 1) == "QUEUED"
        old = sql(worker, SCAN, (0,2))
        assert old == ((101,1),(102,1))

        def rollback_edit():
            assert sql(worker, SCAN, (0,2)) == old
            raise RuntimeError("edit aborted before commit")

        try:
            replace_destination(a, 101, 1, 1, b"not-committed", staged=rollback_edit)
        except RuntimeError as error:
            assert str(error) == "edit aborted before commit"
        else:
            raise AssertionError("expected rollback")
        assert sql(worker, """SELECT revision,address_ref FROM shipment_destination
                               WHERE shipment_id=101 ORDER BY revision""") == ((1,b"A"),)
        # This edit never sends a notification. The wake-up list above still holds revision 1.
        assert replace_destination(a, 101, 1, 1, b"B") == "EDITED"
        assert prepare(worker, 101, 1, b"s:101:r:1") == "STALE"
        assert sql(worker, "SELECT COUNT(*) FROM handoff_intent WHERE shipment_id=101") == ((0,),)
        assert prepare(worker, 102, 1, b"s:102:r:1") == ("FIRST_INTENT",1,b"A")
        # First sweep starts at 0, next segment remembers only scheduling position, not a correctness fence.
        outcomes, cursor = recover(worker, page_size=1, max_pages=1)
        assert outcomes == [(101,2,("FIRST_INTENT",2,b"B"))] and cursor == 101
        outcomes, cursor = recover(worker, page_size=2, max_pages=1, after=cursor)
        assert outcomes == [(103,1,("FIRST_INTENT",1,b"A"))] and cursor == 0
        assert recover(worker, page_size=2, max_pages=1) == ([], 0)
        assert prepare(worker, 101, 2, b"s:101:r:2") == ("READBACK","HANDOFF",2,b"B")
        assert replace_destination(a, 101, 1, 2, b"C") == "RECONCILE_FIRST"
        assert sql(worker, """SELECT shipment_id,operation_id,revision FROM handoff_intent
                               ORDER BY shipment_id""") == (
            (101,b"s:101:r:2",2),(102,b"s:102:r:1",1),(103,b"s:103:r:1",1))
        print("MySQL sweep: uncommitted edit hidden and rolled back; stale A ignored; missed B wakeup "
              "recovered as revision 2, single intent; other parcels remain A; subsequent sweep is empty")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
