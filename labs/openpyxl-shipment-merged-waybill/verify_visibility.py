"""Exercise the visibility policy on serialized three-column shipment files."""
from openpyxl import load_workbook

from import_rows import prepare_xlsx
from test_import_rows import EXPECTED, xlsx


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def blocked(change, reason):
    with xlsx(change) as upload:
        try:
            prepare_xlsx(upload, EXPECTED)
        except ValueError as error:
            require(reason in str(error), str(error))
        else:
            raise AssertionError("accepted " + reason)


def hidden_detail(sheet):
    sheet.row_dimensions[3].hidden = True


def verify():
    with xlsx(hidden_detail) as upload:
        book = load_workbook(upload)
        try:
            sheet = book.active
            rows = range(2, sheet.max_row + 1)
            total = sum(sheet.cell(i, 3).value for i in rows)
            visible = sum(sheet.cell(i, 3).value for i in rows if not sheet.row_dimensions[i].hidden)
            require((visible, total) == (3, 4), "control counts")
            print(f"CHECK unhidden_units={visible} all_units={total}")
        finally:
            book.close()

    blocked(hidden_detail, "第 3 行隐藏")
    blocked(lambda s: s.row_dimensions.group(1, 2, hidden=True), "第 1 行隐藏")
    blocked(lambda s: setattr(s.row_dimensions[4], "hidden", True), "第 4 行隐藏")
    blocked(lambda s: s.column_dimensions.group("B", "C", hidden=True), "隐藏列 B:C")
    blocked(lambda s: setattr(s.column_dimensions["A"], "hidden", True), "隐藏列 A:A")
    blocked(lambda s: setattr(s.sheet_format, "zeroHeight", True), "默认隐藏")
    print("CHECK hidden_detail header last_row grouped_columns tracking_column default_hidden=blocked")

    def restored(sheet):
        hidden_detail(sheet)
        sheet.row_dimensions[3].hidden = False
        sheet.column_dimensions.group("B", "C", hidden=False)
        sheet.row_dimensions[5].hidden = True
        sheet.column_dimensions.group("D", "F", hidden=True)

    with xlsx(restored) as corrected:
        for _ in range(2):
            corrected.seek(0)
            result = prepare_xlsx(corrected, EXPECTED)
            require(result == tuple(EXPECTED.values()), "retry changed lines")
    blocked(lambda s: setattr(s["C3"], "value", 2), "出库清单不符")
    print("CHECK corrected=3_lines/4_units repeat=identical changed_units=blocked")


if __name__ == "__main__":
    verify()
