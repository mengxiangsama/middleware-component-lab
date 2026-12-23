import unittest

import polars as pl

from reconciliation import WAREHOUSE_KEY, attach_warehouse_profiles


class ShipmentJoinTest(unittest.TestCase):
    def setUp(self):
        self.charges = pl.LazyFrame({
            "shipment_id": ["shipment-101", "shipment-102", "shipment-103", "shipment-104"],
            "merchant_id": ["merchant-a", "merchant-a", "merchant-b", "merchant-b"],
            "warehouse_id": ["east", "east", "east", "north"],
            "fee_cents": [1299, 2000, 510, 700],
        })
        self.profiles = pl.LazyFrame({
            "merchant_id": ["merchant-a", "merchant-b"],
            "warehouse_id": ["east", "east"],
            "warehouse_name": ["A 东仓", "B 东仓"],
        })

    def test_join_preserves_fees_and_flags_missing_profiles(self):
        rows = attach_warehouse_profiles(self.charges, self.profiles).collect()
        ordered = rows.select("shipment_id", "warehouse_name", "fee_cents", "profile_found")
        self.assertEqual(ordered.sort("shipment_id").rows(), [
            ("shipment-101", "A 东仓", 1299, True),
            ("shipment-102", "A 东仓", 2000, True),
            ("shipment-103", "B 东仓", 510, True),
            ("shipment-104", None, 700, False),
        ])
        self.assertEqual(rows["fee_cents"].sum(), 4509)

        unmatched = rows.filter(~pl.col("profile_found"))
        self.assertEqual(unmatched["shipment_id"].to_list(), ["shipment-104"])
        self.assertEqual(unmatched["fee_cents"].sum(), 700)
        print("4 shipments; 4509 cents total; merchant-specific warehouse matches")
        print("shipment-104: warehouse profile missing; 700 cents preserved for reconciliation")

    def test_refresh_after_partial_export(self):
        profiles = self.profiles.filter(pl.col("merchant_id") == "merchant-b")
        fresh = attach_warehouse_profiles(self.charges, profiles).collect().sort("shipment_id")
        old = attach_warehouse_profiles(self.charges, self.profiles)
        for column in ("warehouse_name", "profile_found"):
            with self.subTest(column=column):
                result = attach_warehouse_profiles(old.drop(column), profiles).collect()
                self.assertTrue(result.sort("shipment_id").equals(fresh))
        self.assertEqual(fresh["profile_found"].to_list(), [False, False, True, False])

    def test_duplicate_profile_rejected_at_collect(self):
        duplicate = pl.LazyFrame({
            "merchant_id": ["merchant-a"],
            "warehouse_id": ["east"],
            "warehouse_name": ["A 商家东仓备用名称"],
        })
        catalog = pl.concat([self.profiles, duplicate])
        unchecked = self.charges.join(catalog, on=WAREHOUSE_KEY, how="left").collect()
        self.assertEqual(unchecked.height, 6)
        self.assertEqual(unchecked["fee_cents"].sum(), 7808)
        print("duplicate profile would produce 6 rows and inflate fees to 7808 cents")

        plan = attach_warehouse_profiles(self.charges, catalog)
        with self.assertRaisesRegex(pl.exceptions.ComputeError, "m:1") as failure:
            plan.collect()
        print(f"duplicate merchant/warehouse profile rejected: {failure.exception}")


if __name__ == "__main__":
    unittest.main()
