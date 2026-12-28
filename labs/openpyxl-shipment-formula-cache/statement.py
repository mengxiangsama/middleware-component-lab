"""Check a small, one-row-per-shipment settlement against independent approved facts."""
from contextlib import closing

import openpyxl

HEADER = ("shipment_id", "quantity", "unit_cost_cents", "total_cents")


def validate(sheet, row):
    ref, quantity, cents, displayed = sheet[row][:4]
    if ref.data_type != "s" or not ref.value:
        raise ValueError(f"{ref.coordinate}: shipment ID must be literal text")
    for cell in (quantity, cents):
        if cell.data_type != "n" or type(cell.value) is not int or cell.value < 1:
            raise ValueError(f"{cell.coordinate}: expected a positive literal integer")
    total = quantity.value * cents.value
    if displayed.data_type == "f":
        return (ref.value, total, "formula ignored")
    if type(displayed.value) is not int or displayed.value != total:
        raise ValueError(f"{displayed.coordinate}: declared cents do not match")
    return (ref.value, total, "literal checked")


def reconcile(path, approved):
    """Return sorted (shipment, cents) only after all rows and identities match."""
    expected = {}
    for key, units, cents in approved:
        if (type(key) is not str or not key or key.strip() != key or key in expected
                or type(units) is not int or type(cents) is not int or min(units, cents) < 1):
            raise ValueError("invalid approved shipment")
        expected[key] = (units, cents)
    if not expected:
        raise ValueError("empty manifest")

    results = {}
    with closing(openpyxl.load_workbook(path, data_only=False, keep_links=False)) as book:
        if len(book.sheetnames) != 1 or len(book.worksheets) != 1:
            raise ValueError("expected a single worksheet")
        sheet = book.worksheets[0]
        if sheet.merged_cells.ranges or tuple(c.value for c in sheet[1]) != HEADER:
            raise ValueError("unexpected layout")
        for row in range(2, sheet.max_row + 1):
            key, total, _ = validate(sheet, row)
            if key in results or key not in expected:
                raise ValueError(f"A{row}: duplicate or unexpected shipment")
            units, cents = expected[key]
            if sheet.cell(row, 2).value != units:
                raise ValueError(f"B{row}: quantity differs")
            if sheet.cell(row, 3).value != cents:
                raise ValueError(f"C{row}: unit cost differs")
            results[key] = total
    if results.keys() != expected.keys():
        raise ValueError("missing shipment")
    return sorted(results.items())
