"""Two independent workers: transient locks and durable bad-order backoff."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from retry_scan import attempt, candidates, repair_fixture
from run_lab import HERE, check, read, state
from verify import interrupt, main


def poll(db, cutoff, now, limit):
    if not 1 <= limit <= 1000:
        raise ValueError("invalid candidate limit")
    return [(oid, attempt(db, oid, cutoff, now, skip_locked=True))
            for oid in candidates(db, cutoff, now, limit)]


def run(config, data):
    with closing(pymysql.connect(**config)) as admin:
        version, path = read(admin, "SELECT VERSION(), @@datadir")[0]
        check(version == "8.0.46" and Path(path) == data)
        read(admin, "CREATE DATABASE combined_close")
    cfg = dict(config, database="combined_close")
    with (closing(pymysql.connect(**cfg)) as locker,
          closing(pymysql.connect(**cfg)) as a,
          closing(pymysql.connect(**cfg)) as b,
          closing(pymysql.connect(**cfg)) as obs):
        for name in ("schema.sql", "retry-schema.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    read(obs, ddl)
        read(obs, "INSERT INTO shop_order VALUES (1,'PENDING',997),(2,'PENDING',998),(3,'PENDING',999)")
        read(obs, "INSERT INTO sku_stock VALUES (11,7),(22,7),(33,7)")
        read(obs, "INSERT INTO reservation VALUES (1,11,3,FALSE),(3,33,3,FALSE)")
        for db in (a, b):
            read(db, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
            read(db, "SET SESSION innodb_lock_wait_timeout=2")
        locker.begin()
        try:
            check(read(locker, "SELECT id FROM shop_order WHERE id=1 FOR UPDATE") == ((1,),))
            first = poll(a, 1000, 1000, 3)
            check(first == [(1, "skipped_or_missing"), (2, "backoff"), (3, "closed")], first)
            check(read(obs, "SELECT order_id,failures,next_retry_at FROM close_retry") == ((2, 1, 1030),))
            check(state(obs, 1) == ("PENDING", ((0, 7),)))
            check(state(obs, 3) == ("CLOSED", ((1, 10),)))
            check(poll(b, 1000, 1001, 3) == [(1, "skipped_or_missing")])
            print("locked 1 skipped, bad 2 backed off to 1030, healthy 3 closed")
        finally:
            locker.rollback()
        check(poll(b, 1000, 1002, 3) == [(1, "closed")])
        check(poll(a, 1000, 1029, 3) == [])
        check(poll(b, 1000, 1030, 3) == [(2, "backoff")])
        check(poll(a, 1000, 1090, 3) == [(2, "review")])
        check(state(obs, 2) == ("PENDING", ()))
        check(read(obs, "SELECT available FROM sku_stock WHERE sku_id=22") == ((7,),))
        check(poll(b, 1000, 5000, 3) == [])
        repair_fixture(a, 2, 22, 3, 5000)
        check(poll(b, 1000, 5000, 3) == [(2, "closed")])
        check(poll(a, 1000, 5001, 3) == [])
        check(all(state(obs, oid) == ("CLOSED", ((1, 10),)) for oid in (1, 2, 3)))
        check(read(obs, "SELECT COUNT(*) FROM close_retry") == ((0,),))
        print("unlocked 1 closed without a failure mark; repaired 2 returned stock once")
    print(f"MySQL {version}")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=run)
