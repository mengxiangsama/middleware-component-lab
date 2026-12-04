from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook, load_workbook

from import_shipments import read_shipments

ID = 2127309374354919425


class ShipmentWorkbookTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "shipments.xlsx"

    def save(self, entries):
        wb = Workbook()
        try:
            sheet = wb.active
            sheet.title = "shipments"
            sheet.append(("shipment_id", "quantity"))
            for value, count, format_code in entries:
                sheet.append((value, count))
                if format_code is not None:
                    sheet.cell(sheet.max_row, 1).number_format = format_code
            wb.save(self.path)
        finally:
            wb.close()

    def test_text_ids_survive_round_trip_with_exact_values(self):
        ids = ("000123", "123", str(ID), str(ID + 1), "JC-0001-A")
        self.save([(identity, i + 1, "@") for i, identity in enumerate(ids)])
        self.assertEqual(read_shipments(self.path), [(s, i + 1) for i, s in enumerate(ids)])

    def test_number_format_does_not_restore_lost_numeric_id(self):
        self.save([("000123", 1, "@"), (ID, 1, "@")])
        wb = load_workbook(self.path, read_only=True)
        try:
            cell = wb["shipments"]["A3"]
            self.assertEqual(cell.number_format, "@")
            self.assertEqual(cell.data_type, "n")
            self.assertNotEqual(int(cell.value), ID)
        finally:
            wb.close()
        with self.assertRaisesRegex(ValueError, r"shipments!A3"):
            read_shipments(self.path)

    def test_displayed_leading_zeros_do_not_make_id_text(self):
        self.save([(123, 1, "000000")])
        with self.assertRaisesRegex(ValueError, r"shipments!A2"):
            read_shipments(self.path)

    def test_formula_id_and_fractional_quantity_rejected(self):
        for identity, quantity, coordinate in (("=1+1", 1, "A2"), ("000123", 1.5, "B2")):
            with self.subTest(coordinate=coordinate):
                self.save([(identity, quantity, "@")])
                with self.assertRaisesRegex(ValueError, f"shipments!{coordinate}"):
                    read_shipments(self.path)
