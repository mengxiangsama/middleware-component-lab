"""Run the opt-in Quartz test with the warehouse shift schema in a disposable MySQL."""
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import secrets
import subprocess
import sys

import pymysql

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
LEDGER = LAB.parent / "mysql-shipment-shift-coverage"
sys.path.insert(0, str(ROOT / "scripts"))
import lab_mysql_docker


def coverage(cur):
    cur.execute((LEDGER / "coverage.sql").read_text(), dict(
        window_start=datetime(2025, 12, 4, 16), window_end=datetime(2025, 12, 9, 16),
        checked_at=datetime(2025, 12, 9, 3)))
    return [(warehouse, at, state, unmatched, rev)
            for warehouse, at, state, unmatched, _, rev in cur.fetchall()]


def exercise(cfg):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT VERSION()")
        print("MySQL", cur.fetchone()[0], flush=True)
        cur.execute("CREATE DATABASE shift_lab")
        cur.execute("USE shift_lab")
        for statement in (LEDGER / "schema.sql").read_text().split(";"):
            if statement.strip():
                cur.execute(statement)
        cur.execute("""CREATE TABLE expected (
            warehouse VARCHAR(24) NOT NULL, shift_start DATETIME(6) NOT NULL,
            input_revision BIGINT UNSIGNED NOT NULL, parcel VARCHAR(16) NOT NULL,
            PRIMARY KEY(warehouse, shift_start, input_revision, parcel)
        ) ENGINE=InnoDB""")
        cur.execute("CREATE TABLE scanned LIKE expected")
        # An approved roster independent of the Cron expression, in UTC.
        for day in [5, 6, 9]:
            cur.execute("INSERT INTO shift_plan VALUES ('EAST',%s,%s,7)",
                        (datetime(2025, 12, day, 2), datetime(2025, 12, day, 2, 20)))
        cur.execute("""INSERT INTO shift_receipt VALUES
                    ('EAST','2025-12-05 02:00:00',7,2), ('EAST','2025-12-09 02:00:00',7,0)""")
        cur.execute("""INSERT INTO expected VALUES
                    ('EAST','2025-12-06 02:00:00',7,'A'), ('EAST','2025-12-06 02:00:00',7,'B')""")
        cur.execute("INSERT INTO scanned SELECT * FROM expected WHERE parcel='A'")
        # A retry would produce 1 on Friday instead of the recorded 2. Tuesday has no frozen inputs.
        cur.execute("INSERT INTO expected VALUES ('EAST','2025-12-05 02:00:00',7,'C')")
        friday = ('EAST', datetime(2025, 12, 5, 2), 'REPORTED', 2, 7)
        tuesday = ('EAST', datetime(2025, 12, 9, 2), 'REPORTED', 0, 7)
        saturday = datetime(2025, 12, 6, 2)
        assert coverage(cur) == [friday, ('EAST', saturday, 'OVERDUE_NO_RECEIPT', None, 7), tuesday]
        print("Before: Friday=2 Saturday=OVERDUE_NO_RECEIPT/NULL Tuesday=0", flush=True)

        password = secrets.token_hex(24)
        cur.execute("CREATE USER 'reviewer'@'%%' IDENTIFIED BY %s", (password,))
        cur.execute("GRANT SELECT ON shift_lab.* TO 'reviewer'@'%'")
        cur.execute("GRANT INSERT ON shift_lab.shift_receipt TO 'reviewer'@'%'")
        # FOR UPDATE requires a locking privilege in addition to SELECT.
        cur.execute("GRANT UPDATE ON shift_lab.shift_plan TO 'reviewer'@'%'")
        fixture = Path(cfg["ssl_ca"]).with_name("jdbc.properties")
        with fixture.open("x") as out:
            os.chmod(fixture, 0o600)
            out.write(f"port={cfg['port']}\npassword={password}\n")
        try:
            subprocess.run([str(ROOT / "mvnw"), "-B", "-ntp", "-f", str(LAB / "pom.xml"),
                            "clean", "test"], check=True, cwd=ROOT,
                           env={**os.environ, "QUARTZ_SHIFT_FIXTURE": str(fixture)}, timeout=180)
        finally:
            fixture.unlink()
        assert coverage(cur) == [friday, ('EAST', saturday, 'REPORTED', 1, 7), tuesday]
        print("After: Friday=2 Saturday=REPORTED/1 Tuesday=0; 3 receipts, no Sunday or Monday")


if __name__ == "__main__":
    lab_mysql_docker.run("quartz-shift", exercise)
