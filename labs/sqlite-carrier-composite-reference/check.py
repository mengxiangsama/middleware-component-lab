from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

SCHEMA = Path(__file__).with_name("schema.sql").read_text()


def connection(path):
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA foreign_keys=ON")
    if con.execute("PRAGMA foreign_keys").fetchone() != (1,):
        con.close()
        raise RuntimeError("foreign keys are not enabled")
    return con


class ReceiptTests(unittest.TestCase):
    def test_composite_reference_and_state(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "shipments.db"
            with closing(connection(path)) as con, closing(connection(path)) as reader:
                con.executescript(SCHEMA)
                con.executescript("""
                    INSERT INTO label VALUES ('A','000042'),('B','000042');
                    CREATE TABLE legacy(
                       id TEXT PRIMARY KEY, state TEXT, account TEXT, waybill TEXT,
                       FOREIGN KEY(account,waybill) REFERENCES label(account,waybill));
                    INSERT INTO legacy VALUES ('old', 'CREATED', NULL, '000042');
                    INSERT INTO intent VALUES ('new', 'A', 'UNKNOWN', NULL, NULL);
                """)
                self.assertEqual(reader.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(reader.execute(
                    "SELECT id FROM legacy WHERE state='CREATED' AND (account IS NULL OR waybill IS NULL)"
                ).fetchall(), [("old",)])

                change = "UPDATE intent SET state='CREATED',account=?,waybill=? WHERE id='new'"
                for account, waybill, code in (
                    (None, "000042", sqlite3.SQLITE_CONSTRAINT_CHECK),
                    ("A", None, sqlite3.SQLITE_CONSTRAINT_CHECK),
                    (None, None, sqlite3.SQLITE_CONSTRAINT_CHECK),
                    ("B", "000042", sqlite3.SQLITE_CONSTRAINT_CHECK),
                    ("A", "000999", sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY),
                ):
                    with self.subTest(account=account, waybill=waybill):
                        with self.assertRaises(sqlite3.IntegrityError) as ex:
                            con.execute(change, (account, waybill))
                        self.assertEqual(ex.exception.sqlite_errorcode, code)
                        self.assertEqual(reader.execute("SELECT state,account,waybill FROM intent").fetchone(),
                                         ("UNKNOWN", None, None))

                con.execute("BEGIN")
                con.execute(change, ("A", "000042"))
                self.assertEqual(reader.execute("SELECT state FROM intent").fetchone(), ("UNKNOWN",))
                con.commit()
                self.assertEqual(reader.execute("SELECT state,account,waybill FROM intent").fetchone(),
                                 ("CREATED", "A", "000042"))
                self.assertEqual(reader.execute("PRAGMA foreign_key_check").fetchall(), [])
                print(f"SQLite {sqlite3.sqlite_version}: legacy half-key invisible to FK check; "
                      "five invalid transitions keep UNKNOWN; valid A/000042 committed")


if __name__ == "__main__":
    unittest.main()
