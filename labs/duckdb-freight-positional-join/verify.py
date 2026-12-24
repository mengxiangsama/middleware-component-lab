from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import unittest
import duckdb

HERE = Path(__file__).resolve().parent
AUDIT_SQL = (HERE / "reconcile.sql").read_text(encoding="utf-8")

MANIFEST = "account,waybill,warehouse\nA,000042,east\nB,000042,west\nA,42,east\n"
FEES = "account,waybill,cents\nB,000042,900\nA,42,300\nA,000042,1200\n"


class UnmatchedFees(ValueError):
    pass


def stage(db, work, csv):
    manifests = work / "manifest.csv"
    fees = work / "fees.csv"
    manifests.write_text(MANIFEST, encoding="utf-8")
    fees.write_text(csv, encoding="utf-8")
    stage_files(db, manifests, fees)


def stage_files(db, manifests, fees):
    """Use a fresh connection per frozen pair. Discard it on any staging failure."""
    for path, expected in [(manifests, ["account", "waybill", "warehouse"]),
                           (fees, ["account", "waybill", "cents"])]:
        with path.open(encoding="utf-8", newline="") as stream:
            if next(csv.reader(stream, strict=True), None) != expected:
                raise ValueError("unexpected freight header")
    db.execute("""CREATE OR REPLACE TEMP TABLE manifest AS SELECT * FROM read_csv(
        ?, auto_detect=false, header=true, delim=',', strict_mode=true, ignore_errors=false,
        columns={'account':'VARCHAR', 'waybill':'VARCHAR', 'warehouse':'VARCHAR'})""",
        [str(manifests)])
    db.execute("""CREATE OR REPLACE TEMP TABLE fees AS SELECT * FROM read_csv(
        ?, auto_detect=false, header=true, delim=',', strict_mode=true, ignore_errors=false,
        columns={'account':'VARCHAR', 'waybill':'VARCHAR', 'cents':'VARCHAR'})""",
        [str(fees)])


def reconcile(db):
    invalid = db.sql("""SELECT (SELECT count(*) FROM manifest
                                 WHERE account IS NULL OR trim(account)=''
                                    OR waybill IS NULL OR trim(waybill)=''
                                    OR warehouse IS NULL OR trim(warehouse)='')
                          + (SELECT count(*) FROM fees
                              WHERE account IS NULL OR trim(account)=''
                                 OR waybill IS NULL OR trim(waybill)=''
                                 OR NOT regexp_full_match(cents, '[0-9]+')
                                 OR try_cast(cents AS BIGINT) IS NULL)""").fetchone()[0]
    if invalid or not db.sql("SELECT EXISTS (FROM manifest)").fetchone()[0]:
        raise ValueError("invalid required field")
    differences = db.sql(AUDIT_SQL).fetchall()
    if differences:
        raise UnmatchedFees(differences)
    return db.sql("""SELECT account, waybill, warehouse, CAST(cents AS BIGINT) AS cents
                    FROM manifest JOIN fees USING(account, waybill)
                    ORDER BY account, waybill""").fetchall()


class PositionalTest(unittest.TestCase):
    def test_equal_counts_and_total_can_still_be_wrong(self):
        with TemporaryDirectory() as tmp, duckdb.connect(config={"threads": 1}) as db:
            stage(db, Path(tmp), FEES)
            wrong = db.sql("""SELECT m.account, m.waybill, warehouse, CAST(cents AS BIGINT) AS cents
                FROM manifest m POSITIONAL JOIN fees f ORDER BY m.account, m.waybill""").fetchall()
            right = reconcile(db)
            self.assertEqual(sum(r[3] for r in wrong), 2400)
            self.assertEqual(sum(r[3] for r in right), 2400)
            self.assertEqual(wrong, [
                ("A", "000042", "east", 900), ("A", "42", "east", 1200),
                ("B", "000042", "west", 300)])
            self.assertEqual(right, [
                ("A", "000042", "east", 1200), ("A", "42", "east", 300),
                ("B", "000042", "west", 900)])
            print("positional: east 2100 / west 300; by key: east 1500 / west 900; both total 2400")

    def test_duplicates_and_membership(self):
        with TemporaryDirectory() as tmp, duckdb.connect() as db:
            stage(db, Path(tmp), FEES.replace("B,000042,900", "A,000042,900"))
            with self.assertRaises(UnmatchedFees) as bad:
                reconcile(db)
            self.assertEqual(bad.exception.args[0], [
                ("A", "000042", 1, 2), ("B", "000042", 1, 0)])
            stage(db, Path(tmp), FEES.replace("B,000042,900", "B,000099,900"))
            with self.assertRaises(UnmatchedFees) as bad:
                reconcile(db)
            self.assertEqual(bad.exception.args[0], [
                ("B", "000042", 1, 0), ("B", "000099", 0, 1)])
            stage(db, Path(tmp), FEES.replace("B,000042,900", "B,000042,"))
            with self.assertRaisesRegex(ValueError, "invalid required field"):
                reconcile(db)


if __name__ == "__main__":
    print(f"DuckDB {duckdb.__version__}")
    unittest.main()
