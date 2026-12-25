from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from openpyxl import Workbook, load_workbook
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, to_excel

LOCAL = datetime(2026, 12, 4)
EXPECTED_UTC = datetime(2026, 12, 3, 16, tzinfo=timezone.utc)
NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def write_sheet(path, epoch):
    workbook = Workbook()
    workbook.epoch = epoch
    page = workbook.active
    page.append(["shipment_id", "dispatch_time"])
    page.append(["S-100", LOCAL])
    page.append(["S-101", to_excel(LOCAL, epoch=epoch)])  # numeric cell without a date format
    page.append(["S-102", "=DATE(2026,12,4)"])
    page.append(["S-103"])
    page["B4"].number_format = "yyyy-mm-dd"
    workbook.save(path)
    workbook.close()


def literal_dispatch_time(cell, coordinate):
    if not isinstance(cell.value, datetime) or cell.data_type == "f" or not cell.is_date:
        raise ValueError(f"{coordinate}: expected a literal XLSX timestamp")
    # A date-only serial and an explicit midnight can decode identically.
    if cell.number_format not in ("yyyy-mm-dd h:mm:ss", "yyyy-mm-dd hh:mm:ss"):
        raise ValueError(f"{coordinate}: expected warehouse date and time through seconds")
    if cell.value.microsecond:
        raise ValueError(f"{coordinate}: fractional dispatch second")
    return cell.value


def utc_dispatch_time(cell, coordinate):
    local = literal_dispatch_time(cell, coordinate)
    # This import contract defines all timestamps as China warehouse local time.
    return local.replace(tzinfo=ZoneInfo("Asia/Shanghai")).astimezone(timezone.utc)


def raw_number(path):
    with ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    return Decimal(root.find(".//x:c[@r='B2']/x:v", NS).text)


class ExcelDateTest(unittest.TestCase):
    def test_workbook_epoch_differs_but_dispatch_time_does_not(self):
        with tempfile.TemporaryDirectory() as scratch:
            files = []
            for label, epoch in (("1900", WINDOWS_EPOCH), ("1904", MAC_EPOCH)):
                path = Path(scratch) / f"warehouse-{label}.xlsx"
                write_sheet(path, epoch)
                files.append(path)
                book = load_workbook(path, read_only=True, data_only=False)
                try:
                    self.assertEqual(book.epoch, epoch)
                    rows = list(book.active.iter_rows(min_row=2, min_col=2, max_col=2))
                    self.assertEqual(utc_dispatch_time(rows[0][0], "B2"), EXPECTED_UTC)
                    for i, row in enumerate(rows[1:], start=3):
                        with self.assertRaisesRegex(ValueError, f"B{i}: expected a literal XLSX timestamp"):
                            utc_dispatch_time(row[0], f"B{i}")
                finally:
                    book.close()
            distance = raw_number(files[0]) - raw_number(files[1])
            self.assertEqual(distance, Decimal(1462))
            print(f"stored serials differ by {distance} days; both imported as {EXPECTED_UTC.isoformat()}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
