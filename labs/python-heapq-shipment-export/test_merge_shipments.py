import tempfile
import unittest
from pathlib import Path

from merge_shipments import publish_report

HEADER = "shipped_at,shipment_id,freight_cents\n"


class MergeReportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "published.csv"

    def input(self, name, rows):
        path = self.root / name
        path.write_text(HEADER + rows, encoding="utf-8")
        return path

    def test_merge_timestamps_and_break_ties_by_shipment_id(self):
        east = self.input("east.csv", "10,S-101,120\n12,S-103,80\n")
        west = self.input("west.csv", "10,S-102,90\n13,S-104,30\n")
        empty = self.input("empty.csv", "")
        self.assertEqual(publish_report([west, empty, east], self.output), (4, 320))
        self.assertEqual(self.output.read_text(), HEADER +
                         "10,S-101,120\n10,S-102,90\n12,S-103,80\n13,S-104,30\n")

    def test_late_out_of_order_row_keeps_previously_published_file(self):
        east = self.input("east.csv", "10,S-101,120\n12,S-103,80\n11,S-105,40\n")
        west = self.input("west.csv", "10,S-102,90\n")
        self.output.write_text("previous verified report\n")
        with self.assertRaisesRegex(ValueError, "does not strictly increase"):
            publish_report([east, west], self.output)
        self.assertEqual(self.output.read_text(), "previous verified report\n")
        self.assertFalse(list(self.root.glob("*.part")))

    def test_duplicate_across_files_does_not_publish(self):
        east = self.input("east.csv", "10,S-101,120\n")
        west = self.input("west.csv", "10,S-101,120\n")
        with self.assertRaisesRegex(ValueError, "duplicate merge key"):
            publish_report([east, west], self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob("*.part")))
