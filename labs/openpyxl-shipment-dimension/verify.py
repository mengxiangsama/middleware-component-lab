"""Confirm a stale Excel used range isn't proof that a shipment tab is empty."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import re

from openpyxl import Workbook, __version__, load_workbook

HEAD = ("运单", "件数")
ROWS = (("000042", 2), ("42", 5), ("000070", 1))


def expected(actual, want):
    if actual != want:
        raise AssertionError(f"{actual!r} != {want!r}")


def workbook(path, rows):
    book = Workbook()
    tab = book.active
    tab.title = "发货"
    tab.append(HEAD)
    for row in rows:
        tab.append(row)
    try:
        book.save(path)
    finally:
        book.close()


def stale_range(original, changed):
    worksheet = "xl/worksheets/sheet1.xml"
    # Change the used-range metadata in our trusted synthetic fixture only.
    with ZipFile(original) as source, ZipFile(changed, "w") as destination:
        if worksheet not in source.namelist():
            raise AssertionError("missing fixture sheet")
        for name in source.namelist():
            data = source.read(name)
            if name == worksheet:
                data, edits = re.subn(rb'<dimension ref="A1:B[34]"\s*/>', b'<dimension ref="A1:A1"/>', data)
                expected(edits, 1)
            destination.writestr(name, data)


def inspect(path, recover=False, validate=True):
    book = load_workbook(path, read_only=True, data_only=False)
    try:
        tab = book["发货"]
        dimensions = tab.calculate_dimension()
        if not validate:
            return dimensions, list(tab.values)
        if recover and dimensions == "A1:A1":
            # Expected data shape and counts come from the batch's manifest.
            tab.reset_dimensions()
        rows = tab.iter_rows(values_only=True)
        if tuple(next(rows, ())) != HEAD:
            raise ValueError("wrong header")
        count, pieces = 0, 0
        ids = []
        for row in rows:
            count += 1
            if count > 3:
                raise ValueError("unexpected extra rows")
            if (len(row) != 2 or not isinstance(row[0], str) or not row[0].isascii()
                    or not row[0].isdigit() or type(row[1]) is not int or row[1] <= 0):
                raise ValueError(f"bad record on row {count + 1}")
            ids.append(row[0])
            pieces += row[1]
        if count != 3 or pieces != 8:
            raise ValueError(f"manifest mismatch: {count} rows, {pieces} pieces")
        return dimensions, ids, pieces
    finally:
        book.close()


with TemporaryDirectory(prefix="shipment-xlsx-dim-") as work:
    p = Path(work)
    workbook(p / "correct.xlsx", ROWS)
    workbook(p / "genuinely-short.xlsx", ROWS[:2])
    stale_range(p / "correct.xlsx", p / "stale-full.xlsx")
    stale_range(p / "genuinely-short.xlsx", p / "stale-short.xlsx")

    expected(inspect(p / "correct.xlsx"), ("A1:B4", ["000042", "42", "000070"], 8))
    expected(inspect(p / "stale-full.xlsx", validate=False), ("A1:A1", [("运单",)]))
    expected(inspect(p / "stale-full.xlsx", recover=True), ("A1:A1", ["000042", "42", "000070"], 8))
    try:
        inspect(p / "stale-short.xlsx", recover=True)
    except ValueError as exc:
        expected(str(exc), "manifest mismatch: 2 rows, 7 pieces")
        print("short_workbook=REJECTED rows=2 pieces=7")
    else:
        raise AssertionError("missing shipment accepted")

print(f"openpyxl={__version__} normal=A1:B4 stale=A1:A1 visible_header_cells=1")
print("rescanned_ids=000042,42,000070 rows=3 pieces=8")
