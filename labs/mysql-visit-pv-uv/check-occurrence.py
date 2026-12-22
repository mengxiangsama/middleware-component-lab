"""Compare action and occurrence identities using an isolated real MySQL."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import fixture

execute = fixture["execute"]

QUERY = Path(__file__).with_name("occurrence-report.sql").read_text()


def exercise(config, data):
    with closing(pymysql.connect(**config)) as db:
        version, directory = execute(db, "SELECT VERSION(), @@datadir")[0]
        if version != "8.0.46" or Path(directory) != data:
            raise RuntimeError("not pinned isolated MySQL")
        execute(db, "CREATE DATABASE visit_identity_lab")
        execute(db, "USE visit_identity_lab")
        execute(db, """CREATE TABLE visit_inbox (
            storage_id BIGINT UNSIGNED PRIMARY KEY,
            source_key VARBINARY(32) NOT NULL,
            visit_occurrence_id BIGINT UNSIGNED NULL,
            function_id INT UNSIGNED NOT NULL,
            action_code INT UNSIGNED NOT NULL,
            occurred_at DATETIME(6) NOT NULL,
            member_id BIGINT UNSIGNED NULL
        ) ENGINE=InnoDB""")
        assert execute(db, QUERY) == ()
        execute(db, """INSERT INTO visit_inbox VALUES
            (1,'mini',41,907,1,'2026-12-22 15:00:01.012345',NULL),
            (2,'mini',41,907,1,'2026-12-22 15:00:01.012345',NULL),
            (3,'mini',42,907,1,'2026-12-22 15:00:01.012345',NULL),
            (4,'mini',43,907,2,'2026-12-22 15:00:02.000000',92),
            (5,'app', 41,907,1,'2026-12-22 15:00:01.012345',93)""")
        naive = execute(db, """SELECT COUNT(*), COUNT(DISTINCT function_id, action_code),
            COUNT(DISTINCT visit_occurrence_id), COUNT(DISTINCT occurred_at)
            FROM visit_inbox WHERE function_id=907 AND action_code=1""")
        assert naive == ((4, 1, 2, 1),), naive
        expected = (("ok", 907, 1, 3, 2, 1, 1), ("ok", 907, 2, 1, 0, 1, 1))
        actual = execute(db, QUERY)
        assert actual == expected, actual
        blocked = (("blocked", None, None, None, None, None, None),)
        for bad in (
            (6, "mini", 41, 907, 2, "2026-12-22 15:00:01.012345", None),
            (6, "mini", 41, 907, 1, "2026-12-22 15:00:01.012345", 94),
            (6, "mini", None, 907, 1, "2026-12-22 15:00:01.012345", None),
        ):
            db.begin()
            execute(db, "INSERT INTO visit_inbox VALUES (%s,%s,%s,%s,%s,%s,%s)", bad)
            assert execute(db, QUERY) == blocked, bad
            db.rollback()
            assert execute(db, QUERY) == expected
        print(f"MySQL {version}: order raw=4 action=1 global occurrence=2 timestamp=1 scoped PV=3 guest=2 login PV/UV=1/1; bag PV=1")
        print("Cross-action conflict, changed member and missing identity each block publication; rollback restores previous report.")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    fixture["main"](*(Path(arg).resolve() for arg in sys.argv[1:4]), exercise=exercise)
