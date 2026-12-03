import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake

from shipment_merge import SHIPMENT_SCHEMA, merge_shipments


def batch(*shipments):
    return pa.Table.from_pylist([
        {
            "shipment_id": shipment_id,
            "status": status,
            "fee_cents": fee_cents,
            "source_revision": revision,
        }
        for shipment_id, status, fee_cents, revision in shipments
    ], schema=SHIPMENT_SCHEMA)


class ShipmentMergeTest(unittest.TestCase):
    def test_merge_replay_and_late_older_revision(self):
        initial = batch(
            ("shipment-101", "packed", 1299, 1),
            ("shipment-102", "packed", 700, 3),
        )
        incoming = batch(
            ("shipment-101", "dispatched", 1599, 2),
            ("shipment-103", "packed", 2500, 1),
        )
        stale = batch(("shipment-101", "packed", 999, 1))
        expected = batch(
            ("shipment-101", "dispatched", 1599, 2),
            ("shipment-102", "packed", 700, 3),
            ("shipment-103", "packed", 2500, 1),
        )

        with TemporaryDirectory(prefix="delta-shipment-merge-") as temp:
            table_path = Path(temp) / "shipments"
            write_deltalake(table_path, initial)
            self.assertEqual(DeltaTable(table_path).version(), 0)

            merged = merge_shipments(table_path, incoming)
            self.assertEqual(merged["num_target_rows_updated"], 1)
            self.assertEqual(merged["num_target_rows_inserted"], 1)
            latest = DeltaTable(table_path)
            self.assertEqual(latest.version(), 1)
            self.assert_rows(latest, expected)
            print("first MERGE: updated=1, inserted=1, version=1, fee_cents=4799")

            for name, candidate in (("replay", incoming), ("older revision", stale)):
                with self.subTest(batch=name):
                    skipped = merge_shipments(table_path, candidate)
                    self.assertEqual(skipped["num_target_rows_updated"], 0)
                    self.assertEqual(skipped["num_target_rows_inserted"], 0)
                    latest = DeltaTable(table_path)
                    self.assertEqual(latest.version(), 1)
                    self.assert_rows(latest, expected)
                    print(f"{name}: updated=0, inserted=0, version=1")

            history = [(entry["version"], entry["operation"]) for entry in latest.history()]
            self.assertEqual(history, [(1, "MERGE"), (0, "WRITE")])
            log_versions = sorted(int(path.stem) for path in (table_path / "_delta_log").glob("*.json"))
            self.assertEqual(log_versions, [0, 1])
            print(f"transaction history: {history}")

    def assert_rows(self, table, expected):
        rows = table.to_pyarrow_table(engine="datafusion").to_pylist()
        self.assertEqual(sorted(rows, key=lambda row: row["shipment_id"]), expected.to_pylist())
        self.assertEqual(len({row["shipment_id"] for row in rows}), 3)
        self.assertEqual(sum(row["fee_cents"] for row in rows), 4799)


if __name__ == "__main__":
    unittest.main()
