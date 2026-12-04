"""Compare a workbook's stale formula cache with an explicit cents calculation."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def manufacture_cached_fixture(before, after):
    # Test-fixture setup only. This simulates an editor that saved stale cached output.
    with ZipFile(before) as source, ZipFile(after, "w") as target:
        for item in source.infolist():
            content = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                sheet = ET.fromstring(content)
                formula = sheet.find(f".//{NS}c[@r='D2']")
                assert formula is not None and formula.findtext(NS + "f") == "B2*C2"
                result = formula.find(NS + "v")
                if result is None:
                    result = ET.SubElement(formula, NS + "v")
                result.text = "10"  # stale (was 5*2); actual literal inputs are 7 and 2
                content = ET.tostring(sheet)
            target.writestr(item, content)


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


def main():
    with TemporaryDirectory(prefix="xlsx-shipment-formula-") as directory:
        root = Path(directory)
        workbook, edited = root / "before.xlsx", root / "stale-cache.xlsx"
        with closing(openpyxl.Workbook()) as writer:
            table = writer.active
            table.append(["shipment_id", "quantity", "unit_cost_cents", "total_cents"])
            table.append(["000123-1", 7, 2, "=B2*C2"])
            table.append(["000123-2", "=2+3", 2, "=B3*C3"])
            table.append(["000123-3", 4, 3, 11])
            table.append(["000123-4", 4, 3, 12])
            writer.save(workbook)
        manufacture_cached_fixture(workbook, edited)

        with closing(openpyxl.load_workbook(edited, data_only=True)) as cached:
            assert cached.active["D2"].value == 10
        with closing(openpyxl.load_workbook(edited, data_only=False)) as raw:
            table = raw.active
            assert table["D2"].value == "=B2*C2"
            assert validate(table, 2) == ("000123-1", 14, "formula ignored")
            for row, expected in [(3, "B3:"), (4, "D4:")]:
                try:
                    validate(table, row)
                except ValueError as exc:
                    assert str(exc).startswith(expected)
                else:
                    raise AssertionError(f"row {row} must be rejected")
            assert validate(table, 5) == ("000123-4", 12, "literal checked")
    assert not root.exists()
    print(f"openpyxl {openpyxl.__version__}: cached D2=10, recomputed=14; B3 formula and D4 mismatch rejected")


if __name__ == "__main__":
    main()
