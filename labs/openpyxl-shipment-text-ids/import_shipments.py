from pathlib import Path

from openpyxl import load_workbook


def read_shipments(path: Path) -> list[tuple[str, int]]:
    workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        sheet = workbook["shipments"]
        rows = sheet.iter_rows(min_col=1, max_col=2)
        if tuple(cell.value for cell in next(rows, ())) != ("shipment_id", "quantity"):
            raise ValueError("shipments: expected shipment_id and quantity headers")
        output = []
        for row_number, (identity, quantity) in enumerate(rows, 2):
            if identity.value is None and quantity.value is None:
                continue
            value = identity.value
            if identity.data_type not in {"s", "inlineStr"} or type(value) is not str or not value.strip():
                raise ValueError(f"shipments!A{row_number}: shipment ID must be stored as text")
            if quantity.data_type != "n" or type(quantity.value) is not int or quantity.value < 1:
                raise ValueError(f"shipments!B{row_number}: quantity must be a positive integer")
            output.append((value, quantity.value))
        return output
    finally:
        workbook.close()
