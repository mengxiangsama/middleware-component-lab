from contextlib import closing, contextmanager
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


def sql(conn, statement, args=()):
    with conn.cursor() as cur:
        cur.execute(statement, args)
        return cur.fetchall()


@contextmanager
def writer_tx(conn):
    conn.begin()
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin,"SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin,"SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin,"CREATE DATABASE wallet_bag_fixture")
        sql(admin,"USE wallet_bag_fixture")
        for stmt in (LAB / "fixture.sql").read_text().split(";"):
            if stmt.strip():
                sql(admin, stmt)

    def report(conn):
        rows = sql(conn,(LAB / "report.sql").read_text(),{"threshold":5000})
        return {row[0]: row[1:] for row in rows}

    def wallet(conn, member):
        return sql(conn,"SELECT available_points FROM points_wallet WHERE member_id=%s",(member,))[0][0]

    def bag(conn, member):
        return sql(conn,"""SELECT COALESCE(SUM(convertible_points),0) FROM bag_item
                           WHERE member_id=%s AND state='AVAILABLE' AND convertible_points>0""",
                   (member,))[0][0]

    def credit(conn, member):
        sql(conn,"UPDATE points_wallet SET available_points=available_points+1000 WHERE member_id=%s",(member,))

    def remove_item(conn, member):
        sql(conn,"UPDATE bag_item SET state='CONVERTED' WHERE item_id=%s",(100+member,))

    fixed = {3:(5001,0,5001,1),4:(0,5001,5001,1),5:(3000,2000,5000,0)}
    before = {1:(4000,1000,5000,0),2:(4001,1000,5001,1),**fixed}
    after = {1:(5000,0,5000,0),2:(5001,0,5001,1),**fixed}
    split_commit = {1:(5000,1000,6000,1),2:(4001,0,4001,0),**fixed}
    cfg2 = dict(cfg,database="wallet_bag_fixture")
    with (closing(pymysql.connect(**cfg2)) as writer,
          closing(pymysql.connect(**cfg2)) as reader,
          closing(pymysql.connect(**cfg2)) as rr):
        sql(rr,"SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        assert report(reader) == before
        assert {mid for mid, row in before.items() if row[-1]} == {2,3,4}

        # Independent autocommit reads retain opposite legs of the old view.
        stale_bag, stale_wallet = bag(reader,1), wallet(reader,2)
        sql(rr,"START TRANSACTION READ ONLY")
        assert bag(rr,1) == 1000  # Establish the shared snapshot.
        with writer_tx(writer):
            credit(writer,1)
            remove_item(writer,1)
            credit(writer,2)
            remove_item(writer,2)
            assert report(reader) == before  # Uncommitted changes not visible.
        assert report(reader) == after
        assert stale_bag + wallet(reader,1) == 6000
        assert stale_wallet + bag(reader,2) == 4001
        assert wallet(rr,1) + bag(rr,1) == 5000
        assert wallet(rr,2) + bag(rr,2) == 5001
        assert report(rr) == before
        rr.rollback()
        assert report(rr) == after
        print("atomic write: one SELECT preserves membership; split reads falsely see 6000 / 4001; RR same snapshot works")

        with writer_tx(writer):
            sql(writer,"UPDATE points_wallet SET available_points=available_points-1000 WHERE member_id IN (1,2)")
            sql(writer,"UPDATE bag_item SET state='AVAILABLE' WHERE item_id IN (101,102)")
        assert report(reader) == before
        with writer_tx(writer):
            credit(writer,1)       # Only wallet leg for member 1.
            remove_item(writer,2)  # Only bag leg for member 2.
        assert report(reader) == split_commit
        sql(rr,"START TRANSACTION READ ONLY")
        assert report(rr) == split_commit  # Real committed intermediate business state.
        with writer_tx(writer):
            remove_item(writer,1)
            credit(writer,2)
        assert report(reader) == after
        assert report(rr) == split_commit
        rr.rollback()
        assert report(rr) == after
        print("separate commits: even one SELECT and RR report 6000 / 4001 until both conversion legs are complete")
        print("strict >5000, wallet-only, bag-only and equal-value distinct items verified")


if __name__ == "__main__":
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
