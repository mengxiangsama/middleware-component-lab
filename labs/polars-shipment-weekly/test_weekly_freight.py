from datetime import date
from pathlib import Path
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
