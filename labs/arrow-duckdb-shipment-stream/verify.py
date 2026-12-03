import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import duckdb
import pyarrow as pa


EVENT_SCHEMA = pa.schema([
    pa.field("shipment_id", pa.int64(), nullable=False),
    pa.field("warehouse", pa.string(), nullable=False),
    pa.field("status", pa.string(), nullable=False),
    pa.field("amount", pa.decimal128(12, 2), nullable=False),
])

SOURCE_BATCHES = (
    (
        (101, "east", "SHIPPED", "0.10"),
        (102, "west", "SHIPPED", "12.30"),
        (103, "east", "PENDING", "99.99"),
    ),
    (
        (104, "east", "SHIPPED", "0.20"),
        (105, "west", "SHIPPED", "0.05"),
        (106, "north", "PENDING", "5.00"),
    ),
)

REPORT_QUERY = """
    SELECT warehouse,
           list(shipment_id ORDER BY shipment_id) AS shipment_ids,
           count(*) AS shipped_count,
           sum(amount) AS amount,
           typeof(sum(amount)) AS amount_type
    FROM events
    WHERE status = 'SHIPPED'
    GROUP BY warehouse
    ORDER BY warehouse
"""


def emit_batches():
    with pa.ipc.new_stream(sys.stdout.buffer, EVENT_SCHEMA) as stream:
        for shipments in SOURCE_BATCHES:
            rows = [
                {
                    "shipment_id": shipment_id,
                    "warehouse": warehouse,
                    "status": status,
                    "amount": Decimal(amount),
                }
                for shipment_id, warehouse, status, amount in shipments
            ]
            stream.write_batch(pa.RecordBatch.from_pylist(rows, schema=EVENT_SCHEMA))


def report():
    command = [sys.executable, str(Path(__file__).resolve()), "--emit"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as producer:
        with pa.ipc.open_stream(producer.stdout) as reader:
            assert reader.schema == EVENT_SCHEMA, reader.schema
            with duckdb.connect() as database:
                database.register("events", reader)
                rows = database.execute(REPORT_QUERY).fetchall()
        assert producer.wait(timeout=5) == 0, "Producer failed"

    expected = [
        ("east", [101, 104], 2, Decimal("0.30"), "DECIMAL(38,2)"),
        ("west", [102, 105], 2, Decimal("12.35"), "DECIMAL(38,2)"),
    ]
    assert rows == expected, rows
    for warehouse, shipment_ids, count, amount, amount_type in rows:
        print(f"{warehouse}: shipments={shipment_ids}, count={count}, amount={amount} ({amount_type})")


if __name__ == "__main__":
    if sys.argv[1:] == ["--emit"]:
        emit_batches()
    else:
        report()
