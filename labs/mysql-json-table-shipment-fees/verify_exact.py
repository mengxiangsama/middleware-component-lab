from contextlib import closing
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import signal
import sys

import pymysql


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as c:
        c.execute("SELECT VERSION()")
        assert c.fetchone() == ("8.0.46",)
        c.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert c.fetchone()[1]
        c.execute("CREATE DATABASE fee_contract_lab")
        c.execute("USE fee_contract_lab")
        c.execute("SET SESSION sql_mode='STRICT_ALL_TABLES,ONLY_FULL_GROUP_BY'")
        c.execute("CREATE TABLE fee_batch (batch_id INT PRIMARY KEY, payload JSON NOT NULL) ENGINE=InnoDB")
        payloads = [
            '{"fees":[{"amount":12.30},{"amount":-0.25}]}',
            '{"fees":[{"amount":12.345},{"amount":-0.25}]}',
            '{"fees":[{"amount":0}]}',
            '{"fees":[]}',
            '{}',
            '{"fees":[{"amount":null},{"kind":"freight"}]}',
            '{"fees":[{"amount":"12.30"},{"amount":true},{"amount":{"state":"pending"}}]}',
            '{"fees":[{"amount":10000000000}]}',
            '{"fees":{"amount":12.30}}',
            '{"fees":[{"amount":9999999999.99},{"amount":-9999999999.98}]}',
        ]
        c.executemany("INSERT INTO fee_batch VALUES (%s,%s)", enumerate(payloads, 1))
        c.execute("""
            SELECT SUM(j.amount) FROM fee_batch f,
                JSON_TABLE(f.payload, '$.fees[*]' COLUMNS (
                    amount DECIMAL(12,2) PATH '$.amount' ERROR ON EMPTY ERROR ON ERROR)) j
            WHERE f.batch_id=2
        """)
        assert c.fetchone() == (Decimal("12.10"),)
        c.execute("SHOW WARNINGS")
        warns = c.fetchall()
        assert any(code == 1265 for _, code, _ in warns), warns
        print("PASS direct ERROR ON ERROR still rounds 12.345 and reports a warning")

        c.execute(Path(__file__).with_name("exact-fees.sql").read_text())
        raw = c.fetchall()
        expected = (
            (1, "READY", 2, 0, Decimal("12.05")),
            (2, "BAD_FEE", 2, 1, None),
            (3, "READY", 1, 0, Decimal("0.00")),
            (4, "READY", 0, 0, Decimal("0.00")),
            (5, "BAD_ARRAY", 0, 0, None),
            (6, "BAD_FEE", 2, 2, None),
            (7, "BAD_FEE", 3, 3, None),
            (8, "BAD_FEE", 1, 1, None),
            (9, "BAD_ARRAY", 0, 0, None),
            (10, "READY", 2, 0, Decimal("0.01")),
        )
        assert raw == expected, raw
        print("PASS 10 fee batches: exact cents, negative discount, explicit zero and empty array")
        print("PASS reject sub-cent, null/missing, wrong type, overlarge and wrong shape; ±limit leaves 1 cent")


if __name__ == "__main__":
    # The original Docker-based verifier in this directory is also named verify.py.
    path = Path(__file__).resolve().parent.parent / "mysql-commission-settlement" / "verify.py"
    spec = spec_from_file_location("mysql_fee_fixture", path)
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    signal.signal(signal.SIGTERM, fixture.interrupt)
    fixture.main(*(Path(a).resolve() for a in sys.argv[1:]), exercise=exercise)
