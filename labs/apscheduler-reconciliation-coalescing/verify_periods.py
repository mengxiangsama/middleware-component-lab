"""Each launch uses a fresh APScheduler with an in-memory job store."""
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import apscheduler
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
from apscheduler.schedulers.background import BackgroundScheduler

from periods import DDL, sweep


def check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def at(day):
    # UTC midnight = 08:00 in Shanghai.
    return int(datetime(2026, 12, day, tzinfo=timezone.utc).timestamp())


def launch(path, job=sweep):
    scheduler = BackgroundScheduler(timezone=timezone.utc)
    events = []
    done = threading.Event()

    def listen(event):
        events.append(event)
        done.set()

    scheduler.add_listener(listen, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED)
    scheduler.start(paused=True)
    try:
        first = datetime.now(timezone.utc) - timedelta(minutes=3, seconds=15)
        scheduler.add_job(job, "interval", minutes=1, coalesce=True,
                          misfire_grace_time=600, next_run_time=first,
                          args=(path, at(24)))
        scheduler.resume()
        check(done.wait(10), True)
    finally:
        scheduler.shutdown(wait=True)
    check([event.code for event in events], [EVENT_JOB_EXECUTED])
    check(events[0].scheduled_run_time, first + timedelta(minutes=3))
    return events[0].retval


def restart(path):
    return subprocess.Popen([sys.executable, "-B", __file__, str(path)],
                            stdout=subprocess.PIPE, text=True)


def result(child):
    try:
        output, _ = child.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
        raise
    check(child.returncode, 0)
    return output.strip()


def verify(path):
    print("APScheduler", apscheduler.__version__, "SQLite", sqlite3.sqlite_version)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.executescript(DDL)
        db.executemany("INSERT INTO shift VALUES (?,?,?)", [
            ("east-22", at(22), 1), ("east-23", at(23), 0),
            ("west-23", at(23), 1), ("east-24", at(24), 1), ("east-25", at(25), 1),
        ])
        db.executemany("INSERT INTO ticket VALUES (?,?,?)", [
            ("east-22", "expected", "001"), ("east-22", "scanned", "002"),
            ("west-23", "expected", "001"), ("west-23", "scanned", "001"),
            ("east-23", "expected", "003"),
        ])

        def rows():
            return db.execute("SELECT * FROM receipt ORDER BY shift_id").fetchall()

        db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON receipt
                      WHEN NEW.shift_id='west-23'
                      BEGIN SELECT RAISE(ABORT,'second insert failed'); END""")
        try:
            sweep(path, at(24))
        except sqlite3.IntegrityError as exc:
            check(str(exc), "second insert failed")
        else:
            raise AssertionError("expected a failed write")
        check(rows(), [])
        db.execute("DROP TRIGGER fail_second")
        print("second insert failed: 0 receipts after rollback")

        check(result(restart(path)), "east-22 west-23 east-24")
        check(rows(), [("east-22", 1, 1), ("east-24", 0, 0), ("west-23", 0, 0)])
        print("one wake: 3 receipts; east-22 missing=1 unexpected=1; east-23 pending")
        db.execute("UPDATE shift SET sealed=1 WHERE id='east-23'")
        children = [restart(path), restart(path)]
        try:
            check(sorted(result(child) for child in children), ["", "east-23"])
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait()
        check(result(restart(path)), "")
        check(rows(), [("east-22", 1, 1), ("east-23", 1, 0),
                       ("east-24", 0, 0), ("west-23", 0, 0)])
        print("two launches: 1 new receipt; restart: 0 new; total=4, future excluded")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(*launch(sys.argv[1]))
    else:
        with TemporaryDirectory(prefix="shift-recovery-") as folder:
            verify(Path(folder) / "warehouse.db")
