"""Reject an incomplete gzip shipment export before replacing the current report."""
import csv
import gzip
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

HEADER = ["shipment_id", "sku", "quantity"]


def publish(source, target, expected_rows):
    staged_path = None
    imported = 0
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                prefix=".shipment-stage-", dir=target.parent,
                                delete=False) as staged:
            staged_path = Path(staged.name)
            writer = csv.writer(staged, lineterminator="\n")
            with gzip.open(source, "rt", encoding="utf-8", newline="") as payload:
                rows = csv.reader(payload, strict=True)
                if next(rows, None) != HEADER:
                    raise ValueError("invalid template")
                writer.writerow(HEADER)
                for row in rows:
                    if len(row) != 3 or not row[0] or not row[1] or int(row[2]) < 1:
                        raise ValueError("invalid row")
                    imported += 1
                    if imported > expected_rows:
                        raise ValueError("more rows than expected")
                    writer.writerow(row)
            # Force full iteration before publication: footer validation can fail late.
            if imported != expected_rows:
                raise ValueError(f"count mismatch: {imported} != {expected_rows}")
        os.replace(staged_path, target)
        return imported
    finally:
        if staged_path is not None:
            staged_path.unlink(missing_ok=True)


def main():
    with TemporaryDirectory(prefix="gzip-shipment-publish-") as work:
        root = Path(work)
        source = root / "incoming.csv.gz"
        target = root / "current.csv"
        target.write_text("previous verified report\n")
        previous = target.read_bytes()
        prefix = b"shipment_id,sku,quantity\n" + b"".join(
            f"{i:06d}-1,SKU-A,2\n".encode("ascii") for i in range(1000)
        )
        old_part = gzip.compress(prefix, mtime=0)
        complete = old_part + gzip.compress(b"001000-1,SKU-B,3\n", mtime=0)

        source.write_bytes(complete[:-6])
        with gzip.open(source, "rt") as partial:
            assert partial.readline().strip() == ",".join(HEADER)
            assert partial.readline().strip() == "000000-1,SKU-A,2"
        try:
            publish(source, target, 1001)
        except EOFError:
            pass
        else:
            raise AssertionError("truncated footer accepted")
        assert target.read_bytes() == previous

        source.write_bytes(old_part)
        try:
            publish(source, target, 1001)
        except ValueError as exc:
            assert "1000 != 1001" in str(exc), exc
        else:
            raise AssertionError("missing second valid gzip member not noticed")
        assert target.read_bytes() == previous

        source.write_bytes(complete)
        assert publish(source, target, 1001) == 1001
        lines = target.read_text().splitlines()
        assert len(lines) == 1002 and lines[-1] == "001000-1,SKU-B,3"
        assert not list(root.glob(".shipment-stage-*"))
        print("prefix readable, truncated footer rejected; missing valid member rejected; 1001 rows published")
    assert not root.exists()


if __name__ == "__main__":
    main()
