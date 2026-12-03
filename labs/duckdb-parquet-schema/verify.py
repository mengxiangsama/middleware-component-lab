from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb


REPORT = Path(__file__).with_name("report.sql")
EXPECTED_ROWS = [
    (101, "app", 1200, None),
    (102, "web", 1800, None),
    (103, "app", 2800, 200),
    (104, "app", 700, 0),
    (105, "web", 2500, None),
]
EXPECTED_REPORT = [("app", 3, 4700, 2, 200), ("web", 2, 4300, 0, None)]


def write_exports(database, directory):
    old_file = str(directory / "orders-v1.parquet")
    new_file = str(directory / "orders-v2.parquet")
    database.execute("""
        COPY (
            SELECT order_id, channel, gross_cents
            FROM (VALUES (101, 'app', 1200), (102, 'web', 1800))
                 AS old_orders(order_id, channel, gross_cents)
        ) TO ? (FORMAT PARQUET)
    """, [old_file])
    database.execute("""
        COPY (
            SELECT discount_cents, gross_cents, channel, order_id
            FROM (VALUES (200, 2800, 'app', 103), (0, 700, 'app', 104), (NULL, 2500, 'web', 105))
                 AS new_orders(discount_cents, gross_cents, channel, order_id)
        ) TO ? (FORMAT PARQUET)
    """, [new_file])
    return [old_file, new_file]


def verify(database, directory):
    files = write_exports(database, directory)
    old_schema = database.execute("SELECT * FROM read_parquet(?)", [files])
    if "discount_cents" in [column[0] for column in old_schema.description]:
        raise AssertionError("Reading without schema union unexpectedly exposed the new column")

    rows = """
        SELECT order_id, channel, gross_cents, discount_cents
        FROM read_parquet(?, union_by_name = true)
        ORDER BY order_id
    """
    report = REPORT.read_text(encoding="utf-8")
    for file_order in (files, files[::-1]):
        actual_rows = database.execute(rows, [file_order]).fetchall()
        actual_report = database.execute(report, [file_order]).fetchall()
        if actual_rows != EXPECTED_ROWS or actual_report != EXPECTED_REPORT:
            raise AssertionError(f"Unexpected rows or report: {actual_rows!r}, {actual_report!r}")

    print(f"DuckDB {duckdb.__version__}")
    print("Default scan with v1 first omitted discount_cents.")
    print(f"Aligned rows with either file order: {actual_rows}")
    print(f"Report (channel, orders, gross, known discounts, known sum): {actual_report}")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="duckdb-parquet-schema-") as directory, closing(duckdb.connect()) as database:
        verify(database, Path(directory))
