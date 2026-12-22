"""Download, check, and atomically replace one known-shape shipment CSV."""
import csv
import json
import os
import subprocess
import tempfile
from pathlib import Path


DAILY_BYTES = 1_048_576


class Rejected(RuntimeError):
    pass


def download(url: str, pending: Path, *, daily=False) -> dict:
    """Download one configured URL. Daily statements also require response metadata."""
    flags = ["--max-filesize", str(DAILY_BYTES)] if daily else []
    summary = "%{http_code}\\n%{header_json}" if daily else "%{http_code}"
    transfer = subprocess.run(
        [
            "curl", "--disable", "--noproxy", "*", "--silent", "--show-error",
            "--globoff", "--proto", "=http,https", "--fail-with-body",
            "--connect-timeout", "2", "--max-time", "4", *flags,
            "--output", str(pending), "--write-out", summary, "--url", url,
        ],
        capture_output=True, timeout=6, check=False,
    )
    status, _, metadata = transfer.stdout.partition(b"\n")
    if transfer.returncode or status != b"200":
        code = status.decode("ascii") if len(status) == 3 and status.isdigit() else "unknown"
        raise Rejected(f"HTTP {code}, curl {transfer.returncode}")
    if not daily:
        return {}
    try:
        headers = json.loads(metadata)
    except ValueError as exc:
        raise Rejected("missing or malformed response metadata") from exc
    if not isinstance(headers, dict):
        raise Rejected("invalid response metadata")
    return headers


def refresh(url: str, destination: Path) -> None:
    fd, name = tempfile.mkstemp(prefix=destination.name + ".", dir=destination.parent)
    os.close(fd)
    pending = Path(name)
    try:
        download(url, pending)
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
