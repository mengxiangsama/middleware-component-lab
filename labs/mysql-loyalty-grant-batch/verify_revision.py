"""Isolated MySQL: serialize eligibility publication with unposted point grants."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys
from threading import Event

import pymysql

from refund_adjustment import sql, wait_on_primary
from verify import interrupt, main

HEAD = "SELECT approved_revision FROM batch_head WHERE batch_id=%s FOR UPDATE"


class InjectedFailure(Exception):
    pass


def grant(config, batch, revision, member, requested, *, opened=None, after_write=None):
    with closing(pymysql.connect(**config)) as conn:
        if opened is not None:
            opened.put(conn.thread_id())
        conn.begin()
        try:
            current = sql(conn, HEAD, (batch,))
            if not current:
                conn.rollback()
                return ("UNKNOWN_BATCH",)
            active, = current[0]
            prior = sql(conn, "SELECT revision,points FROM grant_receipt "
                              "WHERE batch_id=%s AND member_id=%s FOR UPDATE", (batch, member))
            if prior:
                conn.rollback()
                recorded_revision, recorded_points = prior[0]
                if recorded_points != requested:
                    return ("CHECK_PRIOR_GRANT", recorded_revision, recorded_points)
                return ("POSTED", recorded_revision, recorded_points)
            if active != revision:
                conn.rollback()
                return ("STALE_APPROVAL", active)
            approved = sql(conn, "SELECT points FROM approved_line WHERE batch_id=%s "
                                 "AND revision=%s AND member_id=%s", (batch, revision, member))
            if not approved or approved[0][0] != requested:
                conn.rollback()
                return ("NOT_APPROVED",)
            points, = approved[0]
            with conn.cursor() as cur:
                cur.execute("INSERT INTO grant_receipt VALUES (%s,%s,%s,%s)",
                            (batch, member, revision, points))
                if cur.execute("UPDATE wallet SET points=points+%s WHERE member_id=%s",
                               (points, member)) != 1:
                    conn.rollback()
                    return ("NO_WALLET",)
            if after_write is not None:
                after_write()
            conn.commit()
            return ("APPLIED", revision, points)
        except BaseException:
            conn.rollback()
            raise


def publish(conn, batch, old, new):
    # The caller already staged and validated the immutable approved revision.
    # This compare-and-set takes the same batch PK lock that grant() uses.
    if new <= old:
        raise ValueError("approval revisions must increase")
    with conn.cursor() as cur:
        if cur.execute("UPDATE batch_head SET approved_revision=%s "
                       "WHERE batch_id=%s AND approved_revision=%s", (new,batch,old)) != 1:
            conn.rollback()
            return False
    return True  # Caller owns the commit or rollback.


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as setup:
        sql(setup, "CREATE DATABASE grant_revision")
    cfg = dict(cfg, database="grant_revision")
    with (closing(pymysql.connect(**cfg)) as observe,
          closing(pymysql.connect(**cfg)) as publisher,
          ThreadPoolExecutor(max_workers=2) as pool):
        for ddl in Path(__file__).with_name("revision.sql").read_text().split(";"):
            if ddl.strip():
                sql(observe, ddl)
        sql(observe, "INSERT INTO batch_head VALUES (42,1),(43,1)")
        sql(observe, "INSERT INTO wallet VALUES (1,1000),(2,1000),(3,1000)")
        sql(observe, "INSERT INTO approved_line VALUES "
                     "(42,1,1,500),(42,1,2,300),(42,2,2,450),"
                     "(43,1,3,200),(43,2,3,700)")

        def balance(member):
            return sql(observe, "SELECT points FROM wallet WHERE member_id=%s",(member,))[0][0]

        def count(batch):
            return sql(observe, "SELECT COUNT(*) FROM grant_receipt WHERE batch_id=%s",(batch,))[0][0]

        # Approval publication wins: verify the worker actually waits on the batch PK.
        publisher.begin()
        assert publish(publisher,42,1,2)
        started = Queue()
        late = pool.submit(grant,cfg,42,1,1,500,opened=started)
        wait_on_primary(observe,started.get(timeout=5),publisher.thread_id(),"batch_head",late)
        assert balance(1)==1000 and count(42)==0
        publisher.commit()
        assert late.result(timeout=5)==("STALE_APPROVAL",2)
        assert grant(cfg,42,2,1,500)==("NOT_APPROVED",)
        assert grant(cfg,42,2,2,300)==("NOT_APPROVED",)

        def fail():
            raise InjectedFailure()

        try:
            grant(cfg,42,2,2,450,after_write=fail)
        except InjectedFailure:
            pass
        else:
            raise AssertionError("expected failure before commit")
        assert balance(2)==1000 and count(42)==0
        assert grant(cfg,42,2,2,450)==("APPLIED",2,450)
        assert grant(cfg,42,2,2,450)==("POSTED",2,450)
        assert balance(1)==1000 and balance(2)==1450 and count(42)==1
        print("PASS publication first: old 500 rejected; new 450 rolls back and then posts exactly once")

        def hold():
            written.set()
            if not release.wait(8):
                raise TimeoutError("test did not release posting transaction")

        def publish_43(started):
            with closing(pymysql.connect(**cfg)) as db:
                started.put(db.thread_id())
                db.begin()
                ok = publish(db,43,1,2)
                db.commit()
                return ok

        # Posting wins: wait on the same PK before moving approvals. Original receipt remains.
        written, release = Event(),Event()
        posting_conn, publishing_conn = Queue(),Queue()
        first = pool.submit(grant,cfg,43,1,3,200,opened=posting_conn,after_write=hold)
        try:
            assert written.wait(5)
            second = pool.submit(publish_43,publishing_conn)
            wait_on_primary(observe,publishing_conn.get(timeout=5),posting_conn.get(timeout=5),
                            "batch_head",second)
            assert balance(3)==1000 and count(43)==0
        finally:
            release.set()
        assert first.result(timeout=5)==("APPLIED",1,200)
        assert second.result(timeout=5)
        assert grant(cfg,43,1,3,200)==("POSTED",1,200)
        assert grant(cfg,43,2,3,700)==("CHECK_PRIOR_GRANT",1,200)
        assert balance(3)==1200 and count(43)==1
        print("PASS posting first: old 200 receipt survives revision 2; new 700 cannot add or overwrite it")
        print("MySQL",sql(observe,"SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
