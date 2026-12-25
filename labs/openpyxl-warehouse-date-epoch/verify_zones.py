"""Cross-check local XLSX shipment times against independent warehouse records."""
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH

from verify import literal_dispatch_time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "zoneinfo-dock-local-time"))
from booking_time import BookingTimeError, resolve


def dispatch_utc(cell, coordinate, warehouse_zone, recorded_offset=None):
    local = literal_dispatch_time(cell, coordinate)
    try:
        return resolve(local, warehouse_zone, recorded_offset)
    except BookingTimeError as exc:
        raise ValueError(f"{coordinate}: {exc}") from exc


def verify(path, epoch):
    book = Workbook()
    book.epoch = epoch
    sheet = book.active
    sheet.append(["shipment_id", "dispatch_time"])
    overlap = datetime(2026, 11, 1, 1, 30)
    gap = datetime(2026, 3, 8, 2, 30)
    ordinary = datetime(2026, 11, 1, 3)
    for i, value in enumerate([gap, overlap, overlap, overlap, ordinary, ordinary], 2):
        sheet.append([f"S-{i}", value])
        sheet[f"B{i}"].number_format = "yyyy-mm-dd hh:mm:ss"
    book.save(path)
    book.close()

    zone = "America/New_York"
    offsets = {"S-2": -5, "S-4": -4, "S-5": -5, "S-6": -4}
    book = load_workbook(path, read_only=True, data_only=False)
    try:
        accepted, rejected = {}, {}
        for i, (shipment, cell) in enumerate(book.active.iter_rows(min_row=2), 2):
            hours = offsets.get(shipment.value)
            offset = None if hours is None else timedelta(hours=hours)
            try:
                accepted[shipment.value] = dispatch_utc(cell, f"B{i}", zone, offset)
            except ValueError as exc:
                rejected[shipment.value] = str(exc)
        assert rejected["S-2"].startswith("B2: nonexistent")
        assert rejected["S-3"].startswith("B3: ambiguous")
        assert rejected["S-6"].startswith("B6: offset does not belong")
        assert accepted == {
            "S-4": datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
            "S-5": datetime(2026, 11, 1, 6, 30, tzinfo=UTC),
            "S-7": datetime(2026, 11, 1, 8, tzinfo=UTC),
        }
        print(f"{path.stem} rejected=B2(gap),B3(overlap),B6(offset) UTC=05:30,06:30,08:00")
    finally:
        book.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        for name, epoch in (("1900", WINDOWS_EPOCH), ("1904", MAC_EPOCH)):
            verify(Path(tmp) / f"{name}.xlsx", epoch)
