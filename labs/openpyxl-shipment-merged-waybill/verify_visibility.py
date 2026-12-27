"""Exercise the visibility policy on serialized three-column shipment files."""
from openpyxl import load_workbook
from openpyxl.worksheet.filters import AutoFilter, DynamicFilter, FilterColumn
from openpyxl.worksheet.table import Table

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


def limited(sheet):
    sheet.auto_filter.ref = "A1:C4"
    sheet.auto_filter.add_filter_column(1, ["L-101", "L-103"])


def above_average(sheet):
    sheet.auto_filter.ref = "A1:C4"
    sheet.auto_filter.filterColumn.append(
        FilterColumn(colId=2, dynamicFilter=DynamicFilter(type="aboveAverage"))
    )


def filtered_table(sheet):
    selection = AutoFilter(ref="B1:C4")
    selection.add_filter_column(0, ["L-101"])
    sheet.add_table(Table(displayName="Lines", ref="B1:C4", autoFilter=selection))


def verify_filters():
    with xlsx(limited) as upload:
        book = load_workbook(upload)
        try:
            sheet = book.active
            allowed = set(sheet.auto_filter.filterColumn[0].filters.filter)
            require(all(not sheet.row_dimensions[i].hidden for i in range(2, 5)), "hidden fixture")
            selected = sum(row[2] for row in sheet.iter_rows(min_row=2, values_only=True)
                           if row[1] in allowed)
            require(selected == 3 and sum(x.units for x in EXPECTED.values()) == 4, "filter control")
        finally:
            book.close()

    blocked(limited, "工作表筛选条件")
    blocked(above_average, "工作表筛选条件")
    blocked(filtered_table, "表格筛选条件")
    blocked(lambda s: setattr(s.sheet_properties, "filterMode", True), "筛选模式")

    def clear(sheet):
        limited(sheet)
        sheet.auto_filter.filterColumn.clear()

    with xlsx(clear) as corrected:
        for _ in range(2):
            corrected.seek(0)
            require(prepare_xlsx(corrected, EXPECTED) == tuple(EXPECTED.values()), "cleared filter")
    print("CHECK matched=3 roster=4 hidden=0 list/dynamic/table/mode=blocked cleared=4 repeat=4")


def retained(value):
    def change(sheet):
        # Model a writer that declares the merge without clearing its lower cell.
        sheet.unmerge_cells("A2:A3")
        sheet["A3"] = value
        sheet.merged_cells.add("A2:A3")
    return change


def verify_followers():
    with xlsx(retained("000099")) as upload:
        for streaming, expected in [(False, None), (True, "000099")]:
            upload.seek(0)
            book = load_workbook(upload, read_only=streaming, data_only=False)
            try:
                require(book.active["A3"].value == expected, "merge control")
            finally:
                book.close()

    for value in ("000099", "=A2", "000042", 0):
        blocked(retained(value), "A3: 合并运单非首格")
    with xlsx() as corrected:
        for _ in range(2):
            corrected.seek(0)
            require(prepare_xlsx(corrected, EXPECTED) == tuple(EXPECTED.values()), "clean merge")
    print("CHECK A3 normal=None streaming=000099 blocked=4 corrected=3_lines/4_units")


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
    verify_filters()
    verify_followers()
