"""Stage a small approved local warehouse archive before publishing its CSV."""
import csv
import os
from pathlib import Path
import re
import subprocess
import tempfile

LIMIT = 128 * 1024  # This demo's single batch limit, both compressed and expanded.


def publish(source, target, expected):
    source, target = Path(source).resolve(strict=True), Path(target)
    if source.stat().st_size > LIMIT:
        raise ValueError("compressed input too large")
    scratch = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".warehouse-", delete=False) as out:
            scratch = Path(out.name)
            with subprocess.Popen(
                ["zstd", "-q", "-d", "-c", "--", str(source)],
                stdout=subprocess.PIPE,
            ) as decoder:
                try:
                    size = 0
                    while data := decoder.stdout.read(8192):
                        size += len(data)
                        if size > LIMIT:
                            raise ValueError("decoded input too large")
                        out.write(data)
                except BaseException:
                    decoder.kill()
                    raise
                if decoder.wait() != 0:
                    raise ValueError("decode did not finish successfully")
        rows = {}
        with scratch.open(encoding="utf-8", newline="") as incoming:
            reader = csv.reader(incoming, strict=True)
            if next(reader, None) != ["tracking_no", "units"]:
                raise ValueError("unexpected CSV header")
            for row in reader:
                if (len(row) != 2 or not re.fullmatch(r"[0-9]{6}", row[0])
                        or not re.fullmatch(r"[1-9][0-9]{0,8}", row[1])):
                    raise ValueError("unexpected CSV row")
                if row[0] in rows:
                    raise ValueError("waybill repeated")
                rows[row[0]] = int(row[1])
        if rows != expected:
            raise ValueError("approved waybill roster does not match")
        os.replace(scratch, target)
        return rows
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)
