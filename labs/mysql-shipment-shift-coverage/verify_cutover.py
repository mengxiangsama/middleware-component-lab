"""Apply a new schedule to future starts, keeping earlier obligations and old evidence."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
import importlib.util
from pathlib import Path
from queue import Queue
import signal
import sys
import time

import pymysql

HERE = Path(__file__).resolve().parent
# The monitoring lab has its own verify.py. Resolve this fixture by path in both entry points.
spec = importlib.util.spec_from_file_location("coverage_fixture", HERE / "verify.py")
ledger = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ledger)
EARLY, LATE, NEXT, GRACE = ledger.EARLY, ledger.LATE, ledger.NEXT, ledger.GRACE
fixture = ledger.fixture
sql = fixture.execute
tx = fixture.tx


def lock_schedule(db, warehouse):
    if not sql(db, "SELECT warehouse FROM warehouse_schedule WHERE warehouse=%s FOR UPDATE", (warehouse,)):
        raise ValueError("unknown warehouse")


def activate(db, warehouse, revision, effective, starts, now):
    # The fixture clock is injected; a production control plane must sample
    # trusted current time after obtaining the lock, not use a client's time.
    lock_schedule(db, warehouse)
    prior = sql(db, """SELECT revision,from_at FROM schedule_epoch WHERE warehouse=%s
                       ORDER BY from_at DESC LIMIT 1 FOR SHARE""", (warehouse,))
    if prior:
        last, previous = prior[0]
        if effective <= max(now, previous) or revision <= last:
            return "STALE_OR_RETROACTIVE"
    if not starts or len({s for s, _ in starts}) != len(starts) or any(s < effective or d <= s for s, d in starts):
        raise ValueError("invalid replacement schedule")
    sql(db, "INSERT INTO schedule_epoch VALUES (%s,%s,%s)", (warehouse, revision, effective))
    for start, due in starts:
        sql(db, "INSERT INTO epoch_shift VALUES (%s,%s,%s,%s)", (warehouse, revision, start, due))
    return "ACTIVATED"


def record(db, warehouse, revision, start, count):
    # Same warehouse lock as activation. Do not ask only "latest revision":
    # a late receipt for a shift before the cutover still belongs to the old epoch.
    lock_schedule(db, warehouse)
    active = sql(db, """SELECT revision FROM schedule_epoch
                        WHERE warehouse=%s AND from_at<=%s
                        ORDER BY from_at DESC LIMIT 1 FOR SHARE""", (warehouse, start))
    if active != ((revision,),):
        return "STALE_EPOCH"
    key = (warehouse, revision, start)
    if not sql(db, """SELECT 1 FROM epoch_shift WHERE warehouse=%s AND revision=%s
                      AND shift_start=%s FOR SHARE""", key):
        return "UNPLANNED"
    old = sql(db, """SELECT unmatched_count FROM epoch_receipt
                     WHERE warehouse=%s AND revision=%s AND shift_start=%s FOR SHARE""", key)
    if old:
        return "REPLAY" if old == ((count,),) else "CONFLICT"
    sql(db, "INSERT INTO epoch_receipt VALUES (%s,%s,%s,%s)", (*key, count))
    return "RECORDED"


def view(db, check):
    with db.cursor() as cur:
        cur.execute((HERE / "cutover.sql").read_text(),
                    dict(checked_at=check, window_start=EARLY, window_end=NEXT+GRACE))
        return {(w, start): (rev, status, count) for w, rev, start, status, count, _due in cur.fetchall()}


def exercise(cfg, _):
    new_start = LATE + timedelta(minutes=30)
    check = NEXT
    with closing(pymysql.connect(**cfg)) as worker, closing(pymysql.connect(**cfg)) as observer:
        assert sql(observer, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(observer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(worker, "CREATE DATABASE shift_cutover_lab")
        for db in (worker, observer):
            db.select_db("shift_cutover_lab")
        for stmt in (HERE / "cutover-schema.sql").read_text().split(";"):
            if stmt.strip():
                sql(worker, stmt)
        with tx(worker):
            sql(worker, "INSERT INTO warehouse_schedule VALUES ('east'),('west')")
            for w in ("east", "west"):
                assert activate(worker, w, 1, EARLY, [(s, s+GRACE) for s in (EARLY, LATE)],
                                EARLY-timedelta(hours=1)) == "ACTIVATED"
            assert record(worker, "east", 1, LATE, 0) == "RECORDED"  # early old result
            assert record(worker, "west", 1, LATE, 3) == "RECORDED"
        start_view = view(observer, check)
        assert start_view["east", LATE] == (1, "REPORTED", 0)
        plan = [(new_start, new_start+GRACE)]
        before_cutover = LATE-timedelta(minutes=1)
        worker.begin()
        assert activate(worker, "east", 2, LATE, plan, before_cutover) == "ACTIVATED"
        assert view(observer, check) == start_view
        worker.rollback()
        assert view(observer, check) == start_view
        waiting = Queue()

        def old_worker():
            with closing(pymysql.connect(**(cfg | {"database": "shift_cutover_lab"}))) as other:
                sql(other, "SET SESSION innodb_lock_wait_timeout=8")
                waiting.put(sql(other, "SELECT CONNECTION_ID()")[0][0])
                with tx(other):
                    return record(other, "east", 1, LATE, 0)

        holder = sql(worker, "SELECT CONNECTION_ID()")[0][0]
        with ThreadPoolExecutor(max_workers=1) as pool:
            with tx(worker):
                assert activate(worker, "east", 2, LATE, plan, before_cutover) == "ACTIVATED"
                job = pool.submit(old_worker)
                other = waiting.get(timeout=4)
                deadline = time.monotonic() + 4
                while not sql(observer, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                      AND l.OBJECT_NAME='warehouse_schedule' AND l.INDEX_NAME='PRIMARY'
                """, (other, holder)):
                    assert not job.done() and time.monotonic() < deadline
                    time.sleep(.02)
                assert view(observer, check) == start_view
            assert job.result(timeout=5) == "STALE_EPOCH"
        changed = view(observer, check)
        assert changed == {
            ("east", EARLY): (1, "OVERDUE_NO_RECEIPT", None),
            ("east", new_start): (2, "OVERDUE_NO_RECEIPT", None),
            ("west", EARLY): (1, "OVERDUE_NO_RECEIPT", None),
            ("west", LATE): (1, "REPORTED", 3),
        }
        assert view(observer, new_start+GRACE-timedelta(microseconds=1))["east", new_start] == (2, "PENDING", None)

        with tx(worker):
            assert activate(worker, "east", 3, new_start, plan, check) == "STALE_OR_RETROACTIVE"
            assert record(worker, "east", 1, EARLY, 7) == "RECORDED"
            assert record(worker, "east", 1, LATE, 0) == "STALE_EPOCH"
            assert record(worker, "east", 2, LATE, 0) == "UNPLANNED"
            assert record(worker, "east", 2, new_start, 0) == "RECORDED"
            assert record(worker, "east", 2, new_start, 0) == "REPLAY"
            assert record(worker, "east", 2, new_start, 9) == "CONFLICT"
            assert view(observer, check) == changed
        assert view(observer, check) == changed | {
            ("east", EARLY): (1, "REPORTED", 7), ("east", new_start): (2, "REPORTED", 0),
        }
        assert sql(observer, """SELECT revision,shift_start,unmatched_count FROM epoch_receipt
                               WHERE warehouse='east' ORDER BY revision,shift_start""") == (
            (1, EARLY, 7), (1, LATE, 0), (2, new_start, 0),
        )
    print("cutover invisible before commit; rolled back plan kept old result; stale Worker waited for warehouse lock")
    print("cutover: old boundary zero kept for audit only; new moved shift pending then missing; other warehouse still 3")
    print("late original early shift 7 remains valid; new shift real 0; stale old worker and retroactive plan refused")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture.interrupt)
    fixture.main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
