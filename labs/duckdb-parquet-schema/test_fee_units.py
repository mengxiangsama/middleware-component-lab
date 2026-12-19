from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

import duckdb

from fee_units import approved_detail


class FeeUnitsTest(unittest.TestCase):
    def test_versions_and_publication_gate(self):
        with tempfile.TemporaryDirectory(prefix="duckdb-fee-unit-") as tmp, duckdb.connect() as db:
            old, new, bad = (Path(tmp) / name for name in ("old.parquet", "new.parquet", "bad.parquet"))
            db.execute("""COPY (SELECT '000042'::VARCHAR AS tracking_no, 2500::BIGINT AS fee_amount)
                          TO ? (FORMAT PARQUET)""", [str(old)])
            db.execute("""COPY (SELECT fee_amount, tracking_no FROM (VALUES
                         (25.00::DECIMAL(12,2), '000099'), (0.00::DECIMAL(12,2), '000100'),
                         (NULL::DECIMAL(12,2), '000101')) AS t(fee_amount,tracking_no))
                         TO ? (FORMAT PARQUET)""", [str(new)])
            db.execute("""COPY (SELECT '000042'::VARCHAR AS tracking_no, 30.00::DECIMAL(12,2) AS fee_amount)
                          TO ? (FORMAT PARQUET)""", [str(bad)])
            naive = db.execute("SELECT SUM(fee_amount) FROM read_parquet(?,union_by_name=true)",
                               [[str(old), str(new)]]).fetchone()
            self.assertEqual((Decimal("2525.00"),), naive)
            manifest = [(old, "cents-v1"), (new, "yuan-v2")]
            want = [("000042", 2500), ("000099", 2500), ("000100", 0), ("000101", None)]
            self.assertEqual(want, approved_detail(db, manifest))
            self.assertEqual(want, approved_detail(db, list(reversed(manifest))))
            values = [x for _, x in want if x is not None]
            self.assertEqual((3, 5000), (len(values), sum(values)))
            with self.assertRaisesRegex(ValueError, "schema does not match"):
                approved_detail(db, [(old, "yuan-v2")])
            with self.assertRaisesRegex(ValueError, "unknown contract"):
                approved_detail(db, [(old, "unapproved")])
            with self.assertRaisesRegex(ValueError, "appears twice"):
                approved_detail(db, [*manifest, (bad, "yuan-v2")])
            with self.assertRaisesRegex(ValueError, "duplicate file"):
                approved_detail(db, [*manifest, manifest[1]])
            with self.assertRaises(FileNotFoundError):
                approved_detail(db, [*manifest, (Path(tmp)/"missing", "yuan-v2")])
            print("DuckDB", db.execute("SELECT version()").fetchone()[0],
                  "union sum=2525.00 mixed units; cents=5000; known 3/4", want)
        self.assertFalse(Path(tmp).exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
