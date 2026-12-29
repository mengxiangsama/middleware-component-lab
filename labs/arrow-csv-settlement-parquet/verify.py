from collections import Counter
from decimal import Decimal
import errno
import os
import subprocess
import sys
from unittest.mock import patch
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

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


def replace_with_validated(payload, path, *, expected_rows):
    """Require an independent batch count, including explicit approval for zero."""
    if type(expected_rows) is not int or expected_rows < 0:
        raise ValueError("expected an independent nonnegative row count")
    rows = parse(payload)
    if rows.num_rows != expected_rows:
        raise ValueError("unexpected settlement row count")
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, suffix=".parquet", delete=False) as f:
        candidate = Path(f.name)
    try:
        parquet.write_table(rows, candidate)
        if parquet.read_schema(candidate) != rows.schema:
            raise ValueError("unexpected Parquet schema")
        expected = Counter(zip(rows["shipment_id"].to_pylist(), rows["amount"].to_pylist()))
        with duckdb.connect() as database:
            actual = database.execute(
                "SELECT shipment_id, amount FROM read_parquet(?)", [str(candidate)]
            ).fetchall()
        if Counter(actual) != expected:
            raise ValueError("settlement rows differ")
        os.replace(candidate, path)
    finally:
        candidate.unlink(missing_ok=True)


REVISED = GOOD.replace(b"19.90", b"20.90")


def limited_write(path):
    # Only the child process gets the smaller soft limit.
    import resource
    import signal

    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (128, hard))
    try:
        replace_with_validated(REVISED, path, expected_rows=4)
    except OSError as error:
        if error.errno != errno.EFBIG:
            raise
    else:
        raise AssertionError("write should exceed 128 bytes")


def verify_recovery(path, original):
    def check_previous():
        assert list(path.parent.iterdir()) == [path]
        assert path.read_bytes() == original
        assert total(path) == Decimal("15.20")

    def total(p):
        with duckdb.connect() as db:
            return db.execute("SELECT sum(amount) FROM read_parquet(?)", [str(p)]).fetchone()[0]

    subprocess.run(
        [sys.executable, "-B", "-c",
         "from verify import limited_write; import sys; limited_write(sys.argv[1])",
         str(path.resolve())],
        cwd=Path(__file__).resolve().parent, check=True,
    )
    check_previous()
    print("EFBIG: previous bytes intact, total=15.20")

    # Inject a readable but wrong output. Both count and total still agree.
    write = parquet.write_table

    def swapped(rows, target):
        write(rows.set_column(1, "amount", rows["amount"].take([1, 0, 2, 3])), target)

    with patch.object(parquet, "write_table", swapped):
        try:
            replace_with_validated(REVISED, path, expected_rows=4)
        except ValueError as error:
            assert str(error) == "settlement rows differ"
        else:
            raise AssertionError("swapped amounts accepted")
    check_previous()
    print("swapped amounts: rejected, previous total=15.20")

    for _ in range(2):
        replace_with_validated(REVISED, path, expected_rows=4)
        assert total(path) == Decimal("16.20")
        assert list(path.parent.iterdir()) == [path]
    print("retry and replay: total=16.20, no staging files")


def verify_batch_count(path):
    header = GOOD.splitlines(keepends=True)[0]
    truncated = b"".join(GOOD.splitlines(keepends=True)[:-1])
    replace_with_validated(GOOD, path, expected_rows=4)
    original = path.read_bytes()

    def totals():
        with duckdb.connect() as db:
            return db.execute("SELECT count(*), sum(amount) FROM read_parquet(?)",
                              [str(path)]).fetchone()

    for payload, count in [(header, None), (header, False), (header, 0.0),
                           (header, -1), (header, 4), (truncated, 4), (GOOD, 0)]:
        try:
            replace_with_validated(payload, path, expected_rows=count)
        except ValueError:
            assert path.read_bytes() == original and list(path.parent.iterdir()) == [path]
        else:
            raise AssertionError(f"unconfirmed batch accepted: {count!r}")
    assert totals() == (4, Decimal("15.20"))
    print("header only, short batch and invalid counts held: rows=4 sum=15.20")

    for _ in range(2):
        replace_with_validated(header, path, expected_rows=0)
        assert totals() == (0, None)
        assert parquet.read_schema(path) == parse(GOOD).schema
        assert list(path.parent.iterdir()) == [path]
    replace_with_validated(REVISED, path, expected_rows=4)
    assert totals() == (4, Decimal("16.20"))
    print("confirmed zero and replay: rows=0 sum=NULL; next batch: rows=4 sum=16.20")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("verification requires assertions")
    with TemporaryDirectory(prefix="settlement-count-") as scratch:
        verify_batch_count(Path(scratch) / "report.parquet")
    inferred = csv.read_csv(pa.py_buffer(GOOD))
    assert inferred.schema.field("shipment_id").type == pa.int64(), inferred.schema
    assert inferred.schema.field("amount").type == pa.float64(), inferred.schema
    assert inferred["shipment_id"].to_pylist()[0] == 123

    with TemporaryDirectory(prefix="typed-settlement-parquet-") as scratch:
        result = Path(scratch) / "report.parquet"
        replace_with_validated(GOOD, result, expected_rows=4)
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
                replace_with_validated(broken, result, expected_rows=1)
            except (pa.ArrowInvalid,ValueError):
                assert result.read_bytes()==expected
            else:
                raise AssertionError("invalid settlement file replaced the old one")
    print(f"PyArrow {pa.__version__}, DuckDB {duckdb.__version__}: typed ID=000123, sum=15.20")
    print("implicit types lose the zero prefix; malformed cents and missing data preserve prior Parquet")
    if sys.platform in ("darwin", "linux"):
        with TemporaryDirectory(prefix="settlement-recovery-") as scratch:
            result = Path(scratch) / "report.parquet"
            replace_with_validated(GOOD, result, expected_rows=4)
            verify_recovery(result, result.read_bytes())
