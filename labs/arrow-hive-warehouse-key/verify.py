"""Write real Parquet objects locally and compare inferred and explicit Hive partition types."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq


with TemporaryDirectory(prefix="arrow-warehouse-") as directory:
    root = Path(directory) / "shipments"

    def add(partition, shipment, cents):
        folder = root / partition
        folder.mkdir(parents=True)
        table = pa.table({"shipment": pa.array([shipment], pa.string()),
                          "fee_cents": pa.array([cents], pa.int64())})
        pq.write_table(table, folder / "part.parquet")

    add("warehouse=000042", "ship-0007", 1190)
    add("warehouse=42", "ship-0042", 2600)
    add("legacy", "ship-unknown", 500)

    inferred = ds.dataset(root, format="parquet", partitioning="hive")
    assert inferred.schema.field("warehouse").type == pa.int32(), inferred.schema
    as_number = inferred.to_table(filter=ds.field("warehouse") == 42)
    assert sorted(as_number["shipment"].to_pylist()) == ["ship-0007", "ship-0042"]
    assert pc.sum(as_number["fee_cents"]).as_py() == 3790

    layout = ds.partitioning(pa.schema([("warehouse", pa.string())]), flavor="hive")
    typed = ds.dataset(root, format="parquet", partitioning=layout)
    assert typed.schema.field("warehouse").type == pa.string(), typed.schema
    keep = ds.field("warehouse") == "000042"
    matched = sorted(Path(f.path).parent.name for f in typed.get_fragments(filter=keep))
    assert matched == ["legacy", "warehouse=000042"], matched
    assert typed.to_table(filter=keep).to_pylist() == [
        {"shipment": "ship-0007", "fee_cents": 1190, "warehouse": "000042"},
    ]
    assert typed.to_table(filter=ds.field("warehouse") == "42").to_pylist() == [
        {"shipment": "ship-0042", "fee_cents": 2600, "warehouse": "42"},
    ]
    unknown = typed.to_table(filter=ds.field("warehouse").is_null())
    assert unknown.to_pylist() == [
        {"shipment": "ship-unknown", "fee_cents": 500, "warehouse": None},
    ]

assert not root.exists(), "did not clean the generated Parquet tree"
print(f"PASS PyArrow {pa.__version__}: inferred 42 sums 3790 cents; "
      "typed 000042 returns 1190 cents, typed 42 is 2600, legacy candidate remains null")
