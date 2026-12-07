import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

SCHEMA = pa.schema([
    pa.field("tracking", pa.string(), nullable=False),
    pa.field("fee_cents", pa.int64()),
])
ROWS = [{"tracking": "000021"}, {"tracking": "000022", "fee_cents": 1190},
        {"tracking": "000023", "fee_cents": 0}]


def publish(records, dest):
    # An explicit schema controls projection; validate names before it ignores extras.
    allowed = set(SCHEMA.names)
    for record in records:
        if set(record) - allowed:
            raise ValueError("unknown shipment column")
        if not isinstance(record.get("tracking"), str) or not record["tracking"]:
            raise ValueError("tracking must be nonempty text")
        fee = record.get("fee_cents")
        if fee is not None and type(fee) is not int:
            raise ValueError("fee must be integer cents or null")
    table = pa.Table.from_pylist(records, schema=SCHEMA)
    stage = dest.with_name("pending.parquet")
    pq.write_table(table, stage)
    actual = pq.read_table(stage)
    assert actual.schema.equals(SCHEMA) and actual.to_pylist() == table.to_pylist()
    os.replace(stage, dest)


with TemporaryDirectory(prefix="arrow-late-fee-") as temp:
    root = Path(temp)
    legacy = root / "inferred.parquet"
    fragile = pa.Table.from_pylist(ROWS)
    pq.write_table(fragile, legacy)
    assert pq.read_table(legacy).schema.names == ["tracking"]
    reverse = pa.Table.from_pylist(ROWS[::-1])
    assert reverse.schema.names == ["tracking", "fee_cents"]

    live = root / "published.parquet"
    publish([{"tracking": "000011", "fee_cents": 99}], live)
    old_bytes = live.read_bytes()
    for malformed in ([{"tracking": "000042", "fee_cent": 3}],
                      [{"tracking": "000042", "fee_cents": 1.5}],
                      [{"fee_cents": 1}]):
        try:
            publish(malformed, live)
        except ValueError:
            assert live.read_bytes() == old_bytes
        else:
            raise AssertionError(malformed)
    publish(ROWS, live)
    actual = pq.read_table(live)
    assert actual["fee_cents"].to_pylist() == [None, 1190, 0]
    assert actual["tracking"].to_pylist() == ["000021", "000022", "000023"]
    print(f"PyArrow {pa.__version__}: inference omitted fee_cents when first row had no fee")
    print("explicit Parquet schema: unknown/1190/0 cents, leading zero IDs retained, bad batches leave old file")
