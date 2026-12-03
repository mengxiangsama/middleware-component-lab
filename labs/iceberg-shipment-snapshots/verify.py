"""Read a closed shipment report and a corrected report from real Iceberg snapshots."""

from contextlib import closing
from importlib.metadata import version
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.compute as pc
from pyarrow.fs import FileSystem, LocalFileSystem
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog


TABLE = "finance.shipment_amount_events"
CLOSE_TAG = "shipment-close"
SCHEMA = pa.schema([
    pa.field("event_id", pa.string(), nullable=False),
    pa.field("order_id", pa.int64(), nullable=False),
    pa.field("amount_delta_cents", pa.int64(), nullable=False),
])


def expect(actual, expected, description):
    if actual != expected:
        raise AssertionError(f"{description}: expected {expected!r}, got {actual!r}")


def catalog_at(root):
    return SqlCatalog(
        "shipment_audit",
        uri=f"sqlite:///{root / 'catalog.db'}",
        warehouse=(root / "warehouse").as_uri(),
        **{"py-io-impl": "pyiceberg.io.pyarrow.PyArrowFileIO"},
    )


def batch(entries):
    return pa.Table.from_pylist([
        {"event_id": event_id, "order_id": order_id, "amount_delta_cents": cents}
        for event_id, order_id, cents in entries
    ], schema=SCHEMA)


def write_snapshots(root):
    with closing(catalog_at(root)) as catalog:
        catalog.create_namespace("finance")
        table = catalog.create_table(TABLE, schema=SCHEMA, properties={"format-version": "2"})
        table.append(batch([("posted-101", 101, 12_300), ("posted-102", 102, 7_700)]),
                     snapshot_properties={"shipment-batch": "close"})
        closed_id = table.current_snapshot().snapshot_id
        table.manage_snapshots().create_tag(closed_id, CLOSE_TAG).commit()

        # A decimal string preserves the full Iceberg ID in systems that parse JSON numbers as floats.
        (root / "closed-report.json").write_text(json.dumps({
            "table": TABLE,
            "snapshot_id": str(closed_id),
            "tag": CLOSE_TAG,
        }), encoding="utf-8")

        table.append(batch([("late-103", 103, 4_500), ("adjust-102", 102, -1_200)]),
                     snapshot_properties={"shipment-batch": "late-corrections"})


def sum_by_order(rows):
    grouped = rows.group_by("order_id").aggregate([("amount_delta_cents", "sum")])
    return dict(sorted(zip(grouped["order_id"].to_pylist(),
                           grouped["amount_delta_cents_sum"].to_pylist(), strict=True)))


def count_parquet_rows(scan, warehouse):
    rows = 0
    for task in scan.plan_files():
        filesystem, path = FileSystem.from_uri(task.file.file_path)
        expect(isinstance(filesystem, LocalFileSystem), True, "Iceberg data file is local")
        expect(Path(path).resolve().is_relative_to(warehouse.resolve()), True, "Data file is inside warehouse")
        with filesystem.open_input_file(path) as file:
            rows += pq.read_metadata(file).num_rows
    return rows


def verify_snapshots(root):
    expect((root / "catalog.db").is_file(), True, "Persistent SQLite catalog")
    report = json.loads((root / "closed-report.json").read_text(encoding="utf-8"))
    closed_id = int(report["snapshot_id"])
    with closing(catalog_at(root)) as catalog:
        table = catalog.load_table(report["table"])
        current = table.current_snapshot()
        expect(len(table.metadata.snapshots), 2, "Number of data snapshots")
        expect(current.snapshot_id != closed_id, True, "Late corrections advanced the snapshot")
        expect(current.parent_snapshot_id, closed_id, "Current snapshot's parent")
        expect(table.refs()[report["tag"]].snapshot_id, closed_id, "Report tag still points to closed snapshot")

        closed_scan = table.scan(snapshot_id=closed_id)
        current_scan = table.scan()
        closed_rows = closed_scan.to_arrow()
        current_rows = current_scan.to_arrow()
        expect(sorted(closed_rows["event_id"].to_pylist()), ["posted-101", "posted-102"], "Closed events")
        expect(sorted(current_rows["event_id"].to_pylist()),
               ["adjust-102", "late-103", "posted-101", "posted-102"], "Current events")

        closed_orders = sum_by_order(closed_rows)
        current_orders = sum_by_order(current_rows)
        closed_total = pc.sum(closed_rows["amount_delta_cents"]).as_py()
        current_total = pc.sum(current_rows["amount_delta_cents"]).as_py()
        expect(closed_orders, {101: 12_300, 102: 7_700}, "Closed orders in cents")
        expect(current_orders, {101: 12_300, 102: 6_500, 103: 4_500}, "Current orders in cents")
        expect(closed_total, 20_000, "Closed total in cents")
        expect(current_total, 23_300, "Current total in cents")
        expect(count_parquet_rows(closed_scan, root / "warehouse"), 2, "Physical closed Parquet rows")
        expect(count_parquet_rows(current_scan, root / "warehouse"), 4, "Physical current Parquet rows")

        print(f"Closed snapshot {closed_id} ({report['tag']}): {closed_orders}, total cents={closed_total}")
        print(f"Current snapshot {current.snapshot_id}: {current_orders}, total cents={current_total}")
        print(f"Net adjustment: {current_total - closed_total} cents. Verified 2 and 4 local Parquet rows.")


def main():
    print(f"PyIceberg {version('pyiceberg')}, PyArrow {pa.__version__}, "
          f"SQLAlchemy {version('SQLAlchemy')}, SQLite {sqlite3.sqlite_version}")
    with TemporaryDirectory(prefix="iceberg-shipment-audit-") as path:
        root = Path(path).resolve()
        (root / "warehouse").mkdir()
        write_snapshots(root)
        verify_snapshots(root)


if __name__ == "__main__":
    main()
