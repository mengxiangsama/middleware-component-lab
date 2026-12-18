import io
import unittest

import openpyxl
from openpyxl import Workbook, load_workbook

from import_rows import HEADER, Line, prepare_xlsx

EXPECTED = {
    "L-101": Line("000042", "L-101", 2),
    "L-102": Line("000042", "L-102", 1),
    "L-103": Line("000099", "L-103", 1),
}


def xlsx(change=lambda _: None):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "发货明细"
    sheet.append(HEADER)
    for line in EXPECTED.values():
        sheet.append((line.tracking, line.shipment_line, line.units))
    sheet.merge_cells("A2:A3")
    change(sheet)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    assert buffer.getvalue().startswith(b"PK")
    buffer.seek(0)
    return buffer


class ImportTest(unittest.TestCase):
    def rejects(self, change, reason):
        with xlsx(change) as source:
            with self.assertRaisesRegex(ValueError, reason):
                prepare_xlsx(source, EXPECTED)

    def test_merged_footprint_keeps_two_shipments_and_four_units(self):
        with xlsx() as source:
            workbook = load_workbook(source)
            try:
                self.assertIsNone(workbook.active["A3"].value)
                self.assertEqual(["A2:A3"], [str(r) for r in workbook.active.merged_cells.ranges])
            finally:
                workbook.close()
            source.seek(0)
            result = prepare_xlsx(source, EXPECTED)
        self.assertEqual(tuple(EXPECTED.values()), result)
        self.assertEqual(2, len({line.tracking for line in result}))
        self.assertEqual(4, sum(line.units for line in result))
        print("A2:A3 → 000042 (L-101/L-102, 3 件); 000099 (L-103, 1 件)")

    def test_unmerged_blank_is_not_continuation(self):
        self.rejects(lambda s: s.unmerge_cells("A2:A3"), "A3: 编号")
        self.rejects(lambda s: setattr(s["A4"], "value", None), "A4: 编号")

    def test_wrong_span_keeps_quantity_but_must_not_reassign_line(self):
        def move_span(s):
            s.unmerge_cells("A2:A3")
            s["A3"] = "000099"
            s.merge_cells("A3:A4")
        with xlsx(move_span) as source:
            workbook = load_workbook(source)
            try:
                self.assertEqual(4, sum(workbook.active[f"C{r}"].value for r in (2, 3, 4)))
                self.assertEqual("000099", workbook.active["A3"].value)
            finally:
                workbook.close()
        self.rejects(move_span, "出库清单不符")

    def test_merging_columns_or_header_is_not_approved(self):
        self.rejects(lambda s: s.merge_cells("B3:C3"), "仅允许")
        self.rejects(lambda s: s.merge_cells("A1:A2"), "仅允许")
        self.rejects(lambda s: s.merge_cells("A3:A4"), "重叠")

    def test_text_format_is_not_text_value_and_formula_not_identifier(self):
        def numeric(s):
            s["A2"] = 42
            s["A2"].number_format = "000000"
        self.rejects(numeric, "A2: 编号")
        self.rejects(lambda s: setattr(s["A2"], "value", '=TEXT(42,"000000")'), "A2: 编号")

    def test_duplicate_line_and_missing_quantity_do_not_stage_partial_rows(self):
        self.rejects(lambda s: setattr(s["B4"], "value", "L-102"), "明细号重复")
        self.rejects(lambda s: setattr(s["C4"], "value", None), "C4: 件数")


if __name__ == "__main__":
    print(f"openpyxl {openpyxl.__version__}")
    unittest.main(verbosity=2)
