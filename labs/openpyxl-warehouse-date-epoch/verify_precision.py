"""Check the warehouse whole-second template against actual XLSX files."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH

from verify import EXPECTED_UTC, LOCAL, utc_dispatch_time


def verify(path, epoch):
    book = Workbook()
    book.epoch = epoch
    sheet = book.active
    sheet.append(["shipment_id", "dispatch_time"])
    values = [
        (LOCAL.date(), "yyyy-mm-dd"),
        (LOCAL + timedelta(hours=9), "yyyy-mm-dd"),
        (LOCAL + timedelta(seconds=37), "yyyy-mm-dd hh:mm"),
        (LOCAL + timedelta(milliseconds=100), "yyyy-mm-dd hh:mm:ss"),
        (LOCAL, "yyyy-mm-dd h:mm:ss"),
        (LOCAL + timedelta(seconds=37), "yyyy-mm-dd hh:mm:ss"),
    ]
    for row, (value, fmt) in enumerate(values, start=2):
        sheet.append([f"S-{row}", value])
        sheet[f"B{row}"].number_format = fmt
    book.save(path)
    book.close()

    book = load_workbook(path, read_only=True, data_only=False)
    try:
        cells = [row[0] for row in book.active.iter_rows(min_row=2, min_col=2, max_col=2)]
        assert cells[0].value == cells[4].value == LOCAL
        accepted, rejected = {}, []
        for cell in cells:
            try:
                accepted[cell.coordinate] = utc_dispatch_time(cell, cell.coordinate)
            except ValueError as exc:
                assert str(exc).startswith(cell.coordinate + ":")
                rejected.append(cell.coordinate)
        print(f"{path.stem} accepted={','.join(accepted)} rejected={','.join(rejected)}")
        assert rejected == ["B2", "B3", "B4", "B5"]
        assert accepted == {"B6": EXPECTED_UTC, "B7": EXPECTED_UTC + timedelta(seconds=37)}
        print(f"B6={accepted['B6'].isoformat()} B7={accepted['B7'].isoformat()}")
    finally:
        book.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        for name, epoch in (("1900", WINDOWS_EPOCH), ("1904", MAC_EPOCH)):
            verify(Path(tmp) / f"{name}.xlsx", epoch)
