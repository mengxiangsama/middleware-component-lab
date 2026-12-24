"""Check the single-fee CSV contract before reporting per-warehouse totals."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import duckdb

from verify import FEES, MANIFEST, reconcile, stage_files


class FreightContract(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.manifest = Path(tmp.name) / "manifest.csv"
        self.fees = Path(tmp.name) / "fees.csv"

    def load(self, fees=FEES, manifest=MANIFEST):
        self.manifest.write_text(manifest, encoding="utf-8")
        self.fees.write_text(fees, encoding="utf-8")
        with duckdb.connect() as db:
            stage_files(db, self.manifest, self.fees)
            return reconcile(db)

    def test_same_total_does_not_validate_raw_cents(self):
        bad = FEES.replace("900", "900.4")
        self.fees.write_text(bad, encoding="utf-8")
        with duckdb.connect() as db:
            total = db.execute("""SELECT sum(cents) FROM read_csv(
                ?, auto_detect=false, header=true, delim=',',
                columns={'account':'VARCHAR','waybill':'VARCHAR','cents':'BIGINT'})""",
                               [str(self.fees)]).fetchone()[0]
        self.assertEqual(total, 2400)
        for raw in ("900.4", "-0.1", "9e2", " 900", "+900", "", "9223372036854775808"):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "invalid required"):
                self.load(FEES.replace("900", raw))
        print("BIGINT total=2400 despite 900.4; rejected 7 invalid cents inputs")

    def test_template_and_empty_batch(self):
        with self.assertRaisesRegex(ValueError, "header"):
            self.load(FEES.replace("cents", "yuan"))
        with self.assertRaisesRegex(ValueError, "header"):
            self.load(manifest=MANIFEST.replace("account,waybill", "waybill,account"))
        with self.assertRaisesRegex(ValueError, "invalid required"):
            self.load(FEES.splitlines()[0] + "\n", MANIFEST.splitlines()[0] + "\n")
        print("wrong unit, changed manifest header and two header-only files rejected")

    def test_replay_after_correction(self):
        with self.assertRaises(ValueError):
            self.load(FEES.replace("900", "900.4"))
        fixed = self.load()
        self.assertEqual(fixed, self.load(FEES.replace("900", "00900")))
        self.assertEqual(fixed, [("A", "000042", "east", 1200), ("A", "42", "east", 300),
                                 ("B", "000042", "west", 900)])
        self.assertEqual(self.load(FEES.replace("900", "0"))[-1][-1], 0)
        print("corrected and replayed: east=1500 west=900; explicit zero accepted")


if __name__ == "__main__":
    print("DuckDB", duckdb.__version__)
    unittest.main()
