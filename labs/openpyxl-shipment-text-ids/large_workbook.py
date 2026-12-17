"""Generate an uncompressed XLSX with real shipment rows, no padding or filler sheets."""
from contextlib import closing
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZIP_STORED, ZipFile

from openpyxl import Workbook


COUNT = 420_000


def shipments():
    return [(f"000017-{i:019d}-1", i % 3 + 1) for i in range(COUNT)]


def build(directory: Path):
    draft = directory / "compact.xlsx"
    path = directory / "dispatch.xlsx"
    with closing(Workbook(write_only=True)) as book:
        sheet = book.create_sheet("shipments")
        sheet.append(["shipment_id", "quantity"])
        for row in shipments():
            sheet.append(row)
        book.save(draft)
    # Store the sheet XML without compression to make the byte boundary reproducible.
    with ZipFile(draft) as source, ZipFile(path, "w", ZIP_STORED) as out:
        for name in source.namelist():
            with source.open(name) as src, out.open(name, "w") as dst:
                copyfileobj(src, dst)
    return path
