"""InnoDB expand, synchronize, backfill and read-cutover checks; no production schema."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sys
import time

import pymysql
from verify import main

ROOT = "CASE legacy_mode WHEN 1 THEN 'SHIP' WHEN 2 THEN 'PICKUP' ELSE 'UNKNOWN' END"
NEW = ROOT.replace("legacy_mode", "NEW.legacy_mode")


def gate(c, table):
    c.execute(f"""SELECT COUNT(*),SUM(mode_v2 IS NULL),
              SUM(mode_v2 IS NOT NULL AND NOT (mode_v2 <=> ({ROOT})))
              FROM lab.{table}""")
    return tuple(map(int, c.fetchone()))


def row(c, table, id):
    c.execute(f"SELECT legacy_mode,mode_v2 FROM lab.{table} WHERE id=%s", (id,))
    return c.fetchone()


def backfill(cfg, id):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        return c.execute(f"UPDATE lab.guarded SET mode_v2={ROOT} WHERE id=%s AND mode_v2 IS NULL", (id,))


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as old, \
         db.cursor() as admin, old.cursor() as legacy:
        admin.execute("SELECT VERSION()")
        print("MySQL", admin.fetchone()[0])
        admin.execute("CREATE DATABASE lab")
        for table in ("naive", "guarded"):
            admin.execute(f"""CREATE TABLE lab.{table} (
                id INT PRIMARY KEY, legacy_mode TINYINT NULL,
                CHECK (legacy_mode IS NULL OR legacy_mode IN (1,2))
            ) ENGINE=InnoDB""")
            admin.execute(f"INSERT INTO lab.{table} VALUES (10,1),(20,2),(30,NULL)")
            admin.execute(f"ALTER TABLE lab.{table} ADD COLUMN mode_v2 VARCHAR(10) NULL, ALGORITHM=INSTANT")
            assert gate(admin, table) == (3,3,0)
        # Anti-example: a worker retains the old value while an old service changes the row.
        admin.execute("SELECT legacy_mode FROM lab.naive WHERE id=10")
        assert admin.fetchone() == (1,)
        legacy.execute("UPDATE lab.naive SET legacy_mode=2 WHERE id=10")
        admin.execute("UPDATE lab.naive SET mode_v2='SHIP' WHERE id=10")
        admin.execute(f"UPDATE lab.naive SET mode_v2={ROOT} WHERE id IN (20,30)")
        assert row(admin, "naive", 10) == (2,"SHIP")
        assert gate(admin, "naive") == (3,0,1)
        print("old snapshot: no NULL, but one wrong order; cutover rejected")

        for event in ("INSERT", "UPDATE"):
            admin.execute(f"""CREATE TRIGGER lab.mode_{event.lower()} BEFORE {event} ON lab.guarded
                              FOR EACH ROW SET NEW.mode_v2={NEW}""")
        assert gate(admin, "guarded") == (3,3,0)
        admin.execute("SELECT id FROM lab.guarded WHERE mode_v2 IS NULL ORDER BY id")
        candidates = [id for (id,) in admin.fetchall()]
        assert candidates == [10,20,30]

        # Hold the old writer's change, then make an actual second session wait on that row.
        with ThreadPoolExecutor(max_workers=1) as pool:
            old.begin()
            try:
                legacy.execute("UPDATE lab.guarded SET legacy_mode=2 WHERE id=10")
                waiting = pool.submit(backfill, cfg, candidates[0])
                until = time.monotonic()+4
                while time.monotonic() < until:
                    admin.execute("SELECT COUNT(*) FROM performance_schema.data_lock_waits")
                    if admin.fetchone()[0]:
                        break
                    time.sleep(.025)
                else:
                    raise AssertionError("real lock wait not observed")
                assert row(admin, "guarded", 10) == (1,None)
                old.commit()
            except Exception:
                old.rollback()
                raise
            assert waiting.result(timeout=6) == 0
        assert row(admin, "guarded", 10) == (2,"PICKUP")
        print("old writer won lock: stale batch updated 0 rows; order 10 stays PICKUP")

        # Insert behind the captured candidate range, and start another old-version update.
        legacy.execute("INSERT INTO lab.guarded(id,legacy_mode) VALUES (5,1)")
        assert row(admin,"guarded",5) == (1,"SHIP")
        assert sum(backfill(cfg, i) for i in candidates[1:]) == 2
        assert row(admin, "guarded", 30) == (None,"UNKNOWN")
        assert gate(admin, "guarded") == (4,0,0)
        assert sum(backfill(cfg, i) for i in candidates) == 0

        old.begin()
        legacy.execute("UPDATE lab.guarded SET legacy_mode=1 WHERE id=20")
        assert row(legacy, "guarded",20) == (1,"SHIP")
        assert row(admin, "guarded",20) == (2,"PICKUP")
        old.rollback()
        assert row(admin, "guarded",20) == (2,"PICKUP")
        legacy.execute("UPDATE lab.guarded SET legacy_mode=1 WHERE id=20")
        assert row(admin, "guarded",20) == (1,"SHIP")
        assert gate(admin, "guarded") == (4,0,0)
        admin.execute("SELECT id,legacy_mode,mode_v2 FROM lab.guarded ORDER BY id")
        assert admin.fetchall() == ((5,1,"SHIP"),(10,2,"PICKUP"),(20,1,"SHIP"),(30,None,"UNKNOWN"))
        print("new order behind cursor included; rollback leaves both unchanged; 4 rows, 0 missing, 0 mismatched")


if __name__ == "__main__":
    main(*(Path(p) for p in sys.argv[1:]), exercise=exercise)
