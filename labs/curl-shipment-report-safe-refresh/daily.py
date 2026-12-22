"""Receive one approved warehouse/day revision. Only for a private local directory."""
import csv
from dataclasses import dataclass
from datetime import date
import fcntl
import os
from pathlib import Path
import re
import tempfile

from refresh import DAILY_BYTES, download, Rejected


def checked(lines):
    result = {}
    for shipment, cents in lines:
        if not isinstance(shipment, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", shipment):
            raise Rejected("invalid shipment ID")
        if shipment in result:
            raise Rejected("duplicate shipment")
        if type(cents) is not int or not 0 <= cents < 10**12:
            raise Rejected("invalid freight")
        result[shipment] = cents
    return tuple(sorted(result.items()))


@dataclass(frozen=True)
class Approval:
    """From an independent closed ledger. An empty tuple explicitly approves zero rows."""
    warehouse: str
    day: str
    revision: int
    lines: tuple

    def __post_init__(self):
        if type(self.lines) is not tuple:
            raise Rejected("approval requires an explicit tuple of charges")
        if not isinstance(self.warehouse, str) or not re.fullmatch(r"[A-Z][A-Z0-9_-]{0,23}", self.warehouse):
            raise Rejected("invalid warehouse")
        try:
            if date.fromisoformat(self.day).isoformat() != self.day:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise Rejected("invalid business date") from exc
        if type(self.revision) is not int or not 1 <= self.revision < 10**12:
            raise Rejected("invalid revision")
        object.__setattr__(self, "lines", checked(self.lines))

    @property
    def scope(self):
        return f"{self.warehouse}/{self.day}/{self.revision}"


def verify_csv(path, approval):
    if path.stat().st_size > DAILY_BYTES:
        raise Rejected("daily CSV too large")

    def rows(reader):
        for row in reader:
            if len(row) != 2 or not re.fullmatch(r"0|[1-9][0-9]{0,11}", row[1]):
                raise Rejected("invalid detail")
            yield row[0], int(row[1])

    try:
        with path.open(encoding="utf-8", newline="") as source:
            reader = csv.reader(source, strict=True)
            if next(reader, None) != ["shipment_id", "freight_cents"]:
                raise Rejected("unexpected CSV header")
            if checked(rows(reader)) != approval.lines:
                raise Rejected("shipment charges differ from approval")
    except (UnicodeError, csv.Error) as exc:
        raise Rejected("unreadable CSV") from exc


def _resolve(folder, approval, candidate=None):
    """Serialize the final decision across processes. Downloading never holds it."""
    with (folder / ".publish.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        target = folder / f"r{approval.revision:012d}.csv"
        latest = max((p.name for p in folder.iterdir() if re.fullmatch(r"r[0-9]{12}\.csv", p.name)),
                     default="")
        if latest > target.name:
            raise Rejected("newer revision installed")
        if latest == target.name:
            verify_csv(target, approval)
            return target
        if candidate is None:
            return None

        # One directory entry publishes both version and complete bytes. Never overwrite.
        os.link(candidate, target)
        return target


def current(root: Path, approval: Approval) -> Path:
    """Require the approved revision. Never fall back to a stale day or another warehouse."""
    folder = root / approval.warehouse / approval.day
    if folder.is_dir():
        path = _resolve(folder, approval)
        if path is not None:
            return path
    raise Rejected("approved revision not ready")


def receive(root: Path, approval: Approval, url: str) -> Path:
    folder = root / approval.warehouse / approval.day
    folder.mkdir(parents=True, exist_ok=True)
    existing = _resolve(folder, approval)
    if existing is not None:
        return existing

    with tempfile.NamedTemporaryFile(dir=folder, prefix=".incoming-", delete=False) as stream:
        candidate = Path(stream.name)
    try:
        headers = download(url, candidate, daily=True)
        if headers.get("x-report-scope") != [approval.scope]:
            raise Rejected("missing, ambiguous or wrong report scope")
        verify_csv(candidate, approval)
        return _resolve(folder, approval, candidate)
    finally:
        candidate.unlink(missing_ok=True)
