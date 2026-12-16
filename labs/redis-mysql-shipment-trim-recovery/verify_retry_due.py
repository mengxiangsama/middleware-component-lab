"""A Stream delivery prompts local work; retry timing and outcome belong to MySQL."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import interrupt, main
from verify_trim import ACK, GROUP, STREAM, isolated_redis, sql


class InjectedFailure(Exception):
    pass


def attempt(db, task, now, *, before_commit=lambda: None):
    db.begin()
    try:
        rows = sql(db, """SELECT run_state, due_at, attempts, address_ready
                         FROM retry_task WHERE task_id=%s FOR UPDATE""", (task,))
        if not rows:
            db.rollback()
            return "UNKNOWN"
        state, due, count, address = rows[0]
        if state in ("DONE", "REVIEW"):
            db.commit()
            return state
        if due > now:
            db.commit()
            return "DEFERRED"

        count += 1
        if address:
            sql(db, "INSERT INTO parcel VALUES (%s,1)", (task,))
            state, next_due, reason = "DONE", None, "LOCAL_PARCEL_WRITTEN"
        elif count >= 2:
            state, next_due, reason = "REVIEW", None, "ADDRESS_STILL_PENDING"
        else:
            state, next_due, reason = "RETRY", now + 60, "ADDRESS_STILL_PENDING"
        sql(db, "INSERT INTO retry_log VALUES (%s,%s,%s,%s)", (task, count, now, reason))
        sql(db, "UPDATE retry_task SET run_state=%s,due_at=%s,attempts=%s WHERE task_id=%s",
            (state, next_due, count, task))
        before_commit()
        db.commit()
        return state
    except BaseException:
        db.rollback()
        raise


def due_tasks(db, now):
    # Filter before LIMIT. Scanning the oldest open row and checking later can starve others.
    return [task for task, in sql(db, """
        SELECT task_id FROM retry_task
        WHERE run_state IN ('READY','RETRY') AND due_at <= %s
        ORDER BY due_at,task_id LIMIT 1
    """, (now,))]


def exercise(cfg, redis, cli, root):
    with closing(pymysql.connect(**cfg)) as db, isolated_redis(redis, cli, root) as wake:
        assert sql(db, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db, "CREATE DATABASE shipment_retry_fixture")
        sql(db, "USE shipment_retry_fixture")
        sql(db, """CREATE TABLE retry_task (
          task_id BIGINT PRIMARY KEY, run_state ENUM('READY','RETRY','DONE','REVIEW') NOT NULL,
          due_at BIGINT NULL, attempts INT NOT NULL, address_ready BOOLEAN NOT NULL,
          INDEX by_due (due_at,task_id)
        ) ENGINE=InnoDB""")
        sql(db, """CREATE TABLE retry_log (
          task_id BIGINT NOT NULL, attempt_no INT NOT NULL, happened_at BIGINT NOT NULL,
          reason VARCHAR(32) NOT NULL, PRIMARY KEY(task_id,attempt_no)
        ) ENGINE=InnoDB""")
        sql(db, "CREATE TABLE parcel (task_id BIGINT PRIMARY KEY, pieces INT NOT NULL) ENGINE=InnoDB")
        sql(db, "INSERT INTO retry_task VALUES (101,'READY',0,0,FALSE),(102,'READY',0,0,TRUE),(103,'READY',120,0,TRUE)")
        assert wake("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"
        signals = [(task, wake("XADD", STREAM, "*", "task_id", task)) for task in (101, 101, 102)]
        _, bad_id = signals[0]

        def pop(owner):
            _, entries = wake("XREADGROUP", "GROUP", GROUP, owner, "COUNT", 1, "STREAMS", STREAM, ">")[0]
            ident, fields = entries[0]
            assert fields[0] == "task_id"
            return int(fields[1]), ident

        def token(ident):
            entry, = wake("XPENDING", STREAM, GROUP, ident, ident, 1)
            return entry[1], entry[3]

        def ack(ident, observed):
            return wake("--eval", ACK, STREAM, ",", GROUP, ident, *observed)

        def fail():
            raise InjectedFailure()

        assert pop("old") == (101, bad_id)
        first = token(bad_id)
        try:
            attempt(db, 101, 0, before_commit=fail)
        except InjectedFailure:
            pass
        else:
            raise AssertionError("failed to inject transaction rollback")
        assert sql(db, "SELECT COUNT(*) FROM retry_log") == ((0,),)
        assert wake("XPENDING", STREAM, GROUP)[0] == 1

        # Commit retry time then lose the ACK. The next Worker reads the disposition.
        assert attempt(db, 101, 0) == "RETRY"
        assert sql(db, "SELECT run_state,due_at,attempts FROM retry_task WHERE task_id=101") == (("RETRY", 60, 1),)
        assert wake("XCLAIM", STREAM, GROUP, "new", 0, bad_id) == [[bad_id, ["task_id","101"]]]
        assert ack(bad_id, first) == 0
        assert attempt(db, 101, 0) == "DEFERRED"
        assert ack(bad_id, token(bad_id)) == 1

        assert pop("new") == signals[1]
        assert attempt(db, 101, 0) == "DEFERRED"
        assert ack(signals[1][1], token(signals[1][1])) == 1

        # A status-only scan of the oldest unfinished ID would pick sleeping work.
        assert sql(db, "SELECT task_id FROM retry_task WHERE run_state IN ('READY','RETRY') ORDER BY task_id LIMIT 1") == ((101,),)
        assert due_tasks(db, 0) == [102]
        assert pop("new") == signals[2]
        assert attempt(db, 102, 0) == "DONE"
        assert ack(signals[2][1], token(signals[2][1])) == 1
        assert wake("XPENDING", STREAM, GROUP)[0] == 0
        assert due_tasks(db, 59) == []
        assert due_tasks(db, 60) == [101]
        # No message left in PEL. The second attempt comes from the authoritative due scan.
        assert attempt(db, 101, 60) == "REVIEW"
        assert attempt(db, 101, 600) == "REVIEW"
        assert due_tasks(db, 119) == []
        assert due_tasks(db, 120) == [103]
        assert attempt(db, 103, 120) == "DONE"
        assert due_tasks(db, 600) == []
        assert sql(db, "SELECT task_id,attempt_no,happened_at FROM retry_log ORDER BY task_id,attempt_no") == (
            (101, 1, 0), (101, 2, 60), (102, 1, 0), (103, 1, 120))
        assert sql(db, "SELECT task_id,pieces FROM parcel ORDER BY task_id") == ((102, 1), (103, 1))
        print("101 parked once until 60 despite rollback, claim and duplicate wake; "
              "102 shipped locally at 0; 101 moved to review at attempt 2; "
              "103 completed by due scan at 120 with no Stream message; PEL empty")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    mysqld, mysql_root, library, redis, cli, root = (Path(p).resolve() for p in sys.argv[1:])
    main(mysqld, mysql_root, library, exercise=lambda cfg, _: exercise(cfg, redis, cli, root))
