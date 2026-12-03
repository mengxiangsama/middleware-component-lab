from pathlib import Path

import pyarrow as pa
from deltalake import DeltaTable


SHIPMENT_SCHEMA = pa.schema([
    pa.field("shipment_id", pa.string(), nullable=False),
    pa.field("status", pa.string(), nullable=False),
    pa.field("fee_cents", pa.int64(), nullable=False),
    pa.field("source_revision", pa.int64(), nullable=False),
])


def merge_shipments(table_path: Path, batch: pa.Table):
    return (
        DeltaTable(table_path)
        .merge(
            source=batch,
            predicate="target.shipment_id = source.shipment_id",
            source_alias="source",
            target_alias="target",
        )
        .when_matched_update(
            updates={
                "status": "source.status",
                "fee_cents": "source.fee_cents",
                "source_revision": "source.source_revision",
            },
            predicate="source.source_revision > target.source_revision",
        )
        .when_not_matched_insert_all()
        .execute()
    )
