"""Download, check, and atomically replace one known-shape shipment CSV."""
import csv
import os
import subprocess
import tempfile
from pathlib import Path


class Rejected(RuntimeError):
    pass


def refresh(url: str, destination: Path) -> None:
    fd, name = tempfile.mkstemp(prefix=destination.name + ".", dir=destination.parent)
    os.close(fd)
    pending = Path(name)
    try:
        transfer = subprocess.run(
            [
                "curl", "--disable", "--noproxy", "*", "--silent", "--show-error",
                "--fail-with-body", "--connect-timeout", "2", "--max-time", "4",
                "--output", str(pending), "--write-out", "%{http_code}", url,
            ],
            capture_output=True, text=True, timeout=6, check=False,
        )
        if transfer.returncode or transfer.stdout != "200":
            raise Rejected(f"HTTP {transfer.stdout}, curl {transfer.returncode}")
        with pending.open(encoding="utf-8", newline="") as source:
            rows = csv.reader(source, strict=True)
            if next(rows, None) != ["shipment_id", "freight_cents"]:
                raise Rejected("unexpected CSV header")
            count = 0
            for row in rows:
                if (len(row) != 2 or not row[0] or not row[1].isascii()
                        or not row[1].isdigit()):
                    raise Rejected("invalid CSV row")
                count += 1
            if count == 0:
                raise Rejected("empty report")
        os.replace(pending, destination)
    finally:
        pending.unlink(missing_ok=True)
