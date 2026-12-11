from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import interrupt, main

LAB = Path(__file__).resolve().parent


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        version, = cur.fetchone()
        assert version == "8.0.46", version
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE wallet_reversal_fixture")
        cur.execute("USE wallet_reversal_fixture")
        for statement in (LAB / "fixture.sql").read_text().split(";"):
            if statement.strip():
                cur.execute(statement)

        def report():
            cur.execute("START TRANSACTION READ ONLY")
            try:
                cur.execute((LAB / "reconcile.sql").read_text())
                rows = cur.fetchall()
            finally:
                conn.rollback()
            result = {(w, debit): values for w, debit, *values in rows}
            assert len(rows) == len(result), rows
            return {key: tuple(values) for key, values in result.items()}

        # debit, posted-credit count, credited units, signed difference, amount, duplicate flag
        expected = {
            (1, 101): (8000, 1, 10000, 2000, "EXCESS", 0),
            (1, 102): (8000, 2, 16000, 8000, "EXCESS", 1),
            (1, 103): (8000, 1, 5000, -3000, "SHORT", 0),
            (1, 104): (8000, 0, 0, -8000, "NO_POSTED_REVERSAL", 0),
            (1, 105): (None, 1, 8000, None, "ORIGINAL_UNVERIFIED", 0),
            (1, 106): (8000, 1, 8000, 0, "MATCHED", 0),
            (1, 107): (8000, 2, 8000, 0, "MATCHED", 1),
            (1, 108): (None, 1, 8000, None, "ORIGINAL_UNVERIFIED", 0),
            (1, 109): (None, 0, 0, None, "ORIGINAL_UNVERIFIED", 0),
            (1, 110): (8000, 0, 0, None, "WINDOW_OPEN", 0),
            (2, 101): (6000, 1, 6000, 0, "MATCHED", 0),
        }
        observed = report()
        assert observed == expected, observed
        print("MySQL", version, "isolated InnoDB over loopback TLS")
        print("8000 debited / 10000 credited: EXCESS +2000; 2 x 8000: EXCESS +8000 and duplicate")
        print("2 x 4000: MATCHED amount but duplicate; pending/failed/unrelated credits excluded")
        print("Missing, pending or wrong-type original: ORIGINAL_UNVERIFIED; same ID across wallets isolated")
        cur.execute("INSERT INTO wallet_entry VALUES (1,105,'REDEEM_DEBIT','POSTED',8000,NULL),"
                    "(1,213,'REVERSAL','POSTED',8000,110)")
        cur.execute("UPDATE wallet_cancel_target SET coverage_confirmed=1 WHERE original_debit_id=110")
        expected[(1, 105)] = expected[(1, 110)] = (8000, 1, 8000, 0, "MATCHED", 0)
        assert report() == expected
        print("After original backfill and window completion with late credit: both MATCHED")


if __name__ == "__main__":
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
