from collections import Counter
from contextlib import closing
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.read_only import EmptyCell


def _template_pair(row):
    # Inspect the entire physical row before skipping blanks or comparing the manifest.
    # Hidden cells and formulas are still content. Formatting by itself is not.
    for cell in row[2:]:
        if cell.value is not None:
            raise ValueError(f"shipments!{cell.coordinate}: unexpected data outside A:B")
    # With no fixed max_col, omitted rows and missing trailing cells are not padded.
    if len(row) < 2:
        return (row[0] if row else EmptyCell()), EmptyCell()
    return row[0], row[1]


def read_shipments(path: Path) -> list[tuple[str, int]]:
    """Validate the two template columns without assuming a complete source batch."""
    workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    with closing(workbook):
        sheet = workbook["shipments"]
        if sheet.sheet_state != "visible":
            raise ValueError("shipments: expected a visible worksheet")
        # Even a plausible range such as A1:B2 can hide real rows in the sheet XML.
        sheet.reset_dimensions()
        with closing(sheet.iter_rows()) as rows:
            if tuple(cell.value for cell in _template_pair(next(rows, ()))) != ("shipment_id", "quantity"):
                raise ValueError("shipments: expected shipment_id and quantity headers")
            output = []
            for row_number, row in enumerate(rows, 2):
                identity, quantity = _template_pair(row)
                if identity.value is None and quantity.value is None:
                    continue
                value = identity.value
                if identity.data_type not in {"s", "inlineStr"} or type(value) is not str or not value.strip():
                    raise ValueError(f"shipments!A{row_number}: shipment ID must be stored as text")
                if quantity.data_type != "n" or type(quantity.value) is not int or quantity.value < 1:
                    raise ValueError(f"shipments!B{row_number}: quantity must be a positive integer")
                output.append((value, quantity.value))
            return output


def validate_manifest(manifest: list[tuple[str, int]]) -> None:
    if not isinstance(manifest, list):
        raise ValueError("expected a shipment manifest")
    for entry in manifest:
        if (not isinstance(entry, tuple) or len(entry) != 2
                or type(entry[0]) is not str or not entry[0].strip()
                or type(entry[1]) is not int or entry[1] < 1):
            raise ValueError("invalid shipment manifest entry")


def read_verified_shipments(path: Path, manifest: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """Match a small batch against an independent list, preserving duplicate counts."""
    validate_manifest(manifest)
    rows = read_shipments(path)
    actual, expected = Counter(rows), Counter(manifest)
    if actual != expected:
        missing = sum((expected - actual).values())
        unexpected = sum((actual - expected).values())
        raise ValueError(f"shipments: manifest mismatch (missing={missing}, unexpected={unexpected})")
    return rows
