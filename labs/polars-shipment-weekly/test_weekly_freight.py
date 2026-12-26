from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import polars as pl

from weekly_freight import weekly_warehouse_freight

EXPORTS = Path(__file__).with_name("fixtures") / "shipments-*.csv"


class WeeklyFreightTest(unittest.TestCase):
    def test_freight_by_warehouse_respects_beijing_weeks_and_half_open_dates(self):
        report = weekly_warehouse_freight(EXPORTS, date(2026, 11, 23), date(2026, 12, 7))
        self.assertIsInstance(report, pl.LazyFrame)

        result = report.collect()
        self.assertEqual(result.rows(), [
            (date(2026, 11, 23), "EAST", 2, 1399),
            (date(2026, 11, 23), "WEST", 1, 350),
            (date(2026, 11, 30), "EAST", 1, 500),
            (date(2026, 11, 30), "WEST", 2, 2350),
        ])
        self.assertEqual(result.schema["total_freight_fen"], pl.Int64)
        print(result)

    def test_numeric_warehouse_codes_are_identifiers(self):
        header = "shipment_id,warehouse,status,shipped_at_utc,freight_fen,carrier\n"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for i, (code, cents) in enumerate([("01", 300), ("1", 450), ("01", 50)]):
                (root / f"part-{i}.csv").write_text(
                    header + f"S{i},{code},SHIPPED,2026-11-29T16:00:00Z,{cents},air\n",
                    encoding="utf-8",
                )
            monday = date(2026, 11, 30)
            query = weekly_warehouse_freight(root / "part-*.csv", monday, date(2026, 12, 7))
            rows = query.collect().rows()
            print("warehouse weekly:", [row[1:] for row in rows])
            self.assertEqual(rows, [(monday, "01", 2, 350), (monday, "1", 1, 450)])
            self.assertEqual(query.collect().rows(), rows)

    def test_overlapping_exports_and_corrections(self):
        header = "shipment_id,warehouse,status,shipped_at_utc,freight_fen,carrier\n"
        first = "01,01,SHIPPED,2026-11-29T16:00:00Z,300,air\n"
        second = "1,01,SHIPPED,2026-11-29T16:00:00Z,150,air\n"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a.csv").write_text(header + first, encoding="utf-8")
            part = root / "b.csv"
            part.write_text(header + second + first, encoding="utf-8")
            monday = date(2026, 11, 30)
            args = (root / "*.csv", monday, date(2026, 12, 7))
            unchecked = weekly_warehouse_freight(*args).collect().rows()
            self.assertEqual(unchecked, [(monday, "01", 3, 750)])
            frozen = weekly_warehouse_freight(*args, overlapping=True)
            for old, new in [
                ("300", "301"), (",01,", ",1,"), ("SHIPPED", "CANCELLED"),
                ("16:00:00", "15:59:59"),
            ]:
                with self.subTest(change=new):
                    part.write_text(header + second + first.replace(old, new), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "conflicting"):
                        weekly_warehouse_freight(*args, overlapping=True)
            self.assertEqual(frozen.collect().rows(), [(monday, "01", 2, 450)])
            for bad in ["", " ", " 01"]:
                part.write_text(header + bad + first[2:], encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "shipment_id"):
                    weekly_warehouse_freight(*args, overlapping=True)
            part.write_text(header + first + second, encoding="utf-8")
            retry = weekly_warehouse_freight(*args, overlapping=True).collect()
            self.assertEqual(retry.rows(), frozen.collect().rows())
            print("overlap: 3/750 -> 2/450; four conflicts blocked; retry 2/450")

    def test_optimized_plan_pushes_status_and_column_selection_into_csv_scan(self):
        report = weekly_warehouse_freight(EXPORTS, date(2026, 11, 23), date(2026, 12, 7))
        plan = report.explain()

        self.assertIn("Csv SCAN", plan)
        scan = plan.partition("Csv SCAN")[2]
        self.assertIn("PROJECT 4/6 COLUMNS", scan)
        self.assertRegex(scan, r'SELECTION: .*col\("status"\).*"SHIPPED"')
        print(plan)


if __name__ == "__main__":
    unittest.main()
