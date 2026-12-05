from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow as pa
import pyarrow.csv as csv
import pyarrow.parquet as parquet


AMOUNT = pa.decimal128(12, 2)
GOOD = b"shipment_id,amount\n000123,19.90\n000124,-5.00\n000125,0.10\n000126,0.20\n"


def parse(payload):
    result = csv.read_csv(pa.py_buffer(payload), convert_options=csv.ConvertOptions(
        column_types={"shipment_id": pa.string(), "amount": AMOUNT}
    ))
    if result.column_names != ["shipment_id", "amount"]:
        raise ValueError("unexpected headers")
    if any(not value for value in result["shipment_id"].to_pylist()) or result["amount"].null_count:
        raise ValueError("required field is missing")
    return result


def replace_with_validated(payload, path):
    rows = parse(payload)
    parquet.write_table(rows, path)


if __name__ == "__main__":
    inferred = csv.read_csv(pa.py_buffer(GOOD))
    assert inferred.schema.field("shipment_id").type == pa.int64(), inferred.schema
    assert inferred.schema.field("amount").type == pa.float64(), inferred.schema
    assert inferred["shipment_id"].to_pylist()[0] == 123

    with TemporaryDirectory(prefix="typed-settlement-parquet-") as scratch:
        result = Path(scratch) / "report.parquet"
        replace_with_validated(GOOD, result)
        expected = result.read_bytes()
        assert parquet.read_schema(result).field("amount").type == AMOUNT
        with duckdb.connect() as database:
            rows = database.execute("SELECT shipment_id,amount FROM read_parquet(?) ORDER BY shipment_id",
                                    [str(result)]).fetchall()
            assert rows == [("000123",Decimal("19.90")), ("000124",Decimal("-5.00")),
                            ("000125",Decimal("0.10")), ("000126",Decimal("0.20"))], rows
            total = database.execute("SELECT sum(amount) FROM read_parquet(?)", [str(result)]).fetchone()
            assert total == (Decimal("15.20"),), total
        for broken in [
            b"shipment_id,amount\n000123,19.999\n",
            b"shipment_id,amount\n000123,\n",
            b"shipment_id,amount\n,19.90\n",
        ]:
            try:
                replace_with_validated(broken,result)
            except (pa.ArrowInvalid,ValueError):
                assert result.read_bytes()==expected
            else:
                raise AssertionError("invalid settlement file replaced the old one")
    print(f"PyArrow {pa.__version__}, DuckDB {duckdb.__version__}: typed ID=000123, sum=15.20")
    print("implicit types lose the zero prefix; malformed cents and missing data preserve prior Parquet")
