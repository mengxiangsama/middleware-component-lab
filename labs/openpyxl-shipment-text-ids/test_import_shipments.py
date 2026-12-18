from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

from import_shipments import read_shipments, read_verified_shipments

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

    def understate_range(self, actual=b"A1:B3"):
        # Change only the declared dimension, leaving all cells intact.
        changed = self.path.with_name("short-range.xlsx")
        with ZipFile(self.path) as src, ZipFile(changed, "w") as dst:
            for info in src.infolist():
                data = src.read(info)
                if info.filename == "xl/worksheets/sheet1.xml":
                    marker = b'<dimension ref="' + actual + b'"'
                    self.assertEqual(data.count(marker), 1)
                    data = data.replace(marker, b'<dimension ref="A1:B2"')
                dst.writestr(info, data)
        return changed

    def test_unexpected_cells_even_when_the_manifest_matches(self):
        expected = [("000123", 2)]
        for column, row, value in (("C", 1, "quantity"), ("C", 2, 0), ("F", 2, False),
                                   ("E", 5, "=1-1"), ("D", 6, " "), ("C", 7, "000999")):
            with self.subTest(column=column, row=row, value=value):
                coordinate = f"{column}{row}"
                with closing(Workbook()) as book:
                    sheet = book.active
                    sheet.title = "shipments"
                    sheet.append(("shipment_id", "quantity"))
                    sheet.append(expected[0])
                    sheet.column_dimensions[column].hidden = True
                    sheet[coordinate] = value
                    book.save(self.path)
                with self.assertRaisesRegex(ValueError, f"shipments!{coordinate}: unexpected"):
                    read_verified_shipments(self.path, expected)

    def test_right_hand_data_beyond_both_declared_limits(self):
        with closing(Workbook()) as book:
            sheet = book.active
            sheet.title = "shipments"
            sheet.append(("shipment_id", "quantity"))
            sheet.append(("000123", 2))
            sheet["G5"], sheet["H5"] = "000999", 7
            book.save(self.path)
        path = self.understate_range(b"A1:H5")
        original = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "shipments!G5: unexpected"):
            read_verified_shipments(path, [("000123", 2)])
        self.assertEqual(path.read_bytes(), original)

    def test_empty_styled_columns_and_skipped_rows_are_not_shipments(self):
        with closing(Workbook()) as book:
            sheet = book.active
            sheet.title = "shipments"
            sheet.append(("shipment_id", "quantity"))
            sheet["C1"].number_format = "@"
            sheet["E2"].number_format = "0"
            sheet["A5"], sheet["B5"] = "000123", 2
            sheet["J5"].number_format = "@"
            book.save(self.path)
        self.assertEqual(read_shipments(self.path), [("000123", 2)])

    def test_plausible_but_short_range_preserves_last_shipment(self):
        expected = [("000123", 2), (str(ID) + "-1", 5)]
        self.save([(s, n, "@") for s, n in expected])
        path = self.understate_range()
        wb = load_workbook(path, read_only=True)
        try:
            sheet = wb["shipments"]
            self.assertEqual(sheet.calculate_dimension(), "A1:B2")
            self.assertEqual(list(sheet.iter_rows(min_row=2, values_only=True)), expected[:1])
        finally:
            wb.close()
        original = path.read_bytes()
        self.assertEqual(read_shipments(path), expected)
        self.assertEqual(read_verified_shipments(path, expected[::-1]), expected)
        self.assertEqual(path.read_bytes(), original)

    def test_invalid_cells_beyond_declared_range_reject_the_batch(self):
        for identity, quantity, cell in ((ID, 1, "A3"), ("=1+1", 1, "A3"), ("000456", 1.5, "B3")):
            with self.subTest(identity=identity, quantity=quantity):
                self.save([("000123", 2, "@"), (identity, quantity, "@")])
                with self.assertRaisesRegex(ValueError, f"shipments!{cell}"):
                    read_shipments(self.understate_range())

    def test_missing_tail_quantity_after_blank_row_reports_physical_coordinate(self):
        self.save([(None, None, None), ("000456", None, "@")])
        with self.assertRaisesRegex(ValueError, "shipments!B3"):
            read_shipments(self.understate_range())

    def test_genuinely_short_workbook_requires_independent_manifest(self):
        self.save([("000123", 2, "@")])
        self.assertEqual(read_shipments(self.path), [("000123", 2)])
        with self.assertRaisesRegex(ValueError, "missing=1, unexpected=0"):
            read_verified_shipments(self.path, [("000123", 2), (str(ID) + "-1", 5)])
        with self.assertRaisesRegex(ValueError, "missing=0, unexpected=1"):
            read_verified_shipments(self.path, [])
        self.save([])
        self.assertEqual(read_verified_shipments(self.path, []), [])

    def test_equal_totals_do_not_prove_the_same_shipments(self):
        a, b = ("000123", 2), ("123", 2)
        self.save([(s, n, "@") for s, n in (a, b, a)])
        self.assertEqual(read_verified_shipments(self.path, [b, a, a]), [a, b, a])
        for wrong, count in (([a, b, b], 1), ([a, a, ("other", 2)], 1),
                             ([a, ("000123", 1), ("123", 3)], 2)):
            with self.subTest(manifest=wrong):
                with self.assertRaisesRegex(ValueError, f"missing={count}, unexpected={count}"):
                    read_verified_shipments(self.path, wrong)

    def test_bad_manifest_does_not_match_by_numeric_coercion(self):
        self.save([("000123", 1, "@")])
        for bad in (None, [("000123", True)], [("000123", 1.0)], [(123, 1)], [("", 1)]):
            with self.subTest(manifest=bad):
                with self.assertRaisesRegex(ValueError, "manifest"):
                    read_verified_shipments(self.path, bad)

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
