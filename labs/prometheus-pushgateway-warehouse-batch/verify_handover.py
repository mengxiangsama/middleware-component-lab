"""Observe a schedule handover through a live Prometheus without restarting the exporter."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
import importlib.util
from pathlib import Path
import secrets
import time

import pymysql

from shift_exporter import exporter
from verify import request
from verify_freshness import A, B, publish, service
from verify_shifts import (INVALID, LEDGER, MISSING, UNKNOWN, check, check_due, configure,
                           next_scrapes, run_lab)

spec = importlib.util.spec_from_file_location("schedule", LEDGER / "verify_cutover.py")
schedule = importlib.util.module_from_spec(spec)
spec.loader.exec_module(schedule)
sql, tx = schedule.sql, schedule.tx


def switch_during_read(cfg, db, port, release):
    # Stall the real coverage SELECT until its old manifest has been replaced.
    with closing(pymysql.connect(**cfg)) as observer, ThreadPoolExecutor(max_workers=1) as pool:
        sql(db, "LOCK TABLES epoch_shift WRITE")
        try:
            response = pool.submit(request, port, "GET", "/metrics")
            deadline = time.monotonic() + 0.8
            while not sql(observer, """SELECT 1 FROM performance_schema.metadata_locks l
                                       JOIN performance_schema.threads t ON t.THREAD_ID=l.OWNER_THREAD_ID
                                       WHERE l.OBJECT_SCHEMA='shift_handover' AND l.OBJECT_NAME='epoch_shift'
                                         AND l.LOCK_STATUS='PENDING' AND t.PROCESSLIST_USER='shift_reader'"""):
                assert not response.done() and time.monotonic() < deadline
                time.sleep(.01)
            release(2)
        finally:
            sql(db, "UNLOCK TABLES")
        assert response.result(timeout=2)[0] == 503
    release(1)
    assert request(port, "GET", "/metrics")[0] == 200
    print("PASS manifest replaced during blocked SELECT: HTTP 503, next stable read 200")


def exercise(cfg, data, gateway, prometheus, work):
    with closing(pymysql.connect(**cfg)) as db:
        version, directory, now = sql(db, "SELECT VERSION(), @@datadir, UTC_TIMESTAMP(6)")[0]
        assert version == "8.0.46" and Path(directory) == data
        sql(db, "CREATE DATABASE shift_handover")
        db.select_db("shift_handover")
        for statement in (LEDGER / "cutover-schema.sql").read_text().split(";"):
            if statement.strip():
                sql(db, statement)
        reader = dict(cfg, database="shift_handover", user="shift_reader",
                      password=secrets.token_hex(24), read_timeout=1)
        sql(db, "CREATE USER 'shift_reader'@'localhost' IDENTIFIED BY %s", (reader["password"],))
        sql(db, "GRANT SELECT ON shift_handover.* TO 'shift_reader'@'localhost'")

        early = now - timedelta(hours=1)
        late = now - timedelta(minutes=15)
        grace = timedelta(minutes=5)
        window = (now - timedelta(hours=2), now + timedelta(hours=2))
        # Reconstruct two releases with the ledger lab's controlled approval clock.
        # Scrapes use real database time, after both deadlines.
        with tx(db):
            sql(db, "INSERT INTO warehouse_schedule VALUES (%s),(%s)", (A, B))
            for wh, starts in [(A, [early, late]), (B, [late])]:
                plan = [(s, s + grace) for s in starts]
                assert schedule.activate(db, wh, 1, early, plan, early - grace) == "ACTIVATED"
            assert schedule.record(db, A, 1, late, 0) == "RECORDED"
            assert schedule.record(db, B, 1, late, 3) == "RECORDED"

        def revise():
            assert schedule.activate(db, A, 2, late, [(late, late + grace)], late - grace) == "ACTIVATED"

        manifest = work / "approved.csv"

        def release(revision):
            # Independent fixture, not a SELECT of the same rows we want to verify.
            rows = [(A, early, 1), (A, late, revision), (B, late, 1)]
            candidate = work / "next.csv"
            candidate.write_text("".join(
                f"{wh},{slot.isoformat()},{(slot + grace).isoformat()},{rev}\n"
                for wh, slot, rev in rows), encoding="ascii")
            candidate.replace(manifest)

        release(1)
        with exporter(reader, *window, schedule_file=manifest) as port:
            switch_during_read(cfg, db, port, release)
            gateway_port, prom = configure(work, port)
            with service(prometheus, prom, work, "--config.file=prometheus.yml", "--storage.tsdb.path=data"), \
                    service(gateway, gateway_port, work):
                pushed = {A: 0, B: 3}
                for wh, count in pushed.items():
                    publish(gateway_port, wh, count, int(time.time()))

                def visible(reported, overdue, latest):
                    counts = ({A: reported, B: 1}, {A: overdue, B: 0}, {A: 0, B: 0})
                    check(prom, pushed, counts, {(MISSING, A)} if overdue else set())
                    check_due(prom, {A: int(latest is not None), B: 1},
                              {B: 3} if latest is None else {A: latest, B: 3})

                def mismatch():
                    check(prom, pushed, ({B: 1}, {B: 0}, {B: 0}), {(INVALID, A)})
                    check_due(prom, {B: 1}, {B: 3})

                visible(1, 1, 0)
                release(2)
                mismatch()
                release(1)
                visible(1, 1, 0)
                print("PASS manifest first: Shanghai hidden, Beijing 3; restore v1, old zero and 1 overdue")

                db.begin()
                revise()
                next_scrapes(prom)
                visible(1, 1, 0)
                db.rollback()
                next_scrapes(prom)
                visible(1, 1, 0)
                with tx(db):
                    revise()
                mismatch()
                print("PASS ledger first: uncommitted and rolled back v2 invisible; commit hides Shanghai only")

                release(2)
                visible(0, 2, None)
                with tx(db):
                    assert schedule.record(db, A, 1, late, 0) == "STALE_EPOCH"
                release(2)
                next_scrapes(prom)
                visible(0, 2, None)
                print("PASS same starts and deadlines: v2 due missing, overdue 2, push still 0/3; old retry refused")

                # A broken source must not leave the last good result on the dashboard.
                manifest.unlink()
                assert request(port, "GET", "/metrics")[0] == 503
                check(prom, pushed, ({}, {}, {}), {(UNKNOWN, None)}, ledger_up=0)
                check_due(prom, {}, {})
                release(2)
                clean = manifest.read_bytes()
                for broken in (b"invalid\n", b"", clean + clean, clean.replace(b",2\n", b",-1\n")):
                    manifest.write_bytes(broken)
                    assert request(port, "GET", "/metrics")[0] == 503
                release(2)
                visible(0, 2, None)
                print("PASS missing and malformed manifest: HTTP 503; restore v2 without restarting, overdue 2")

                with tx(db):
                    assert schedule.record(db, A, 2, late, 5) == "RECORDED"
                    next_scrapes(prom)
                    visible(0, 2, None)
                visible(1, 1, 5)
                with tx(db):
                    assert schedule.record(db, A, 2, late, 5) == "REPLAY"
                    assert schedule.record(db, A, 2, late, 9) == "CONFLICT"
                    assert schedule.record(db, A, 1, early, 7) == "RECORDED"
                visible(2, 0, 5)
                assert sql(db, """SELECT revision,shift_start,unmatched_count FROM epoch_receipt
                                  WHERE warehouse=%s ORDER BY revision,shift_start""", (A,)) == (
                    (1, early, 7), (1, late, 0), (2, late, 5))
                print("PASS v2 commit 5 leaves 1 overdue; v1 backfill 7 clears it; due 5/3, pushed 0/3")


if __name__ == "__main__":
    run_lab(exercise)
