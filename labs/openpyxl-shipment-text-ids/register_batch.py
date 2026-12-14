"""Register a complete small shipment batch against an independent per-part manifest."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Optional

from import_shipments import read_verified_shipments


@dataclass(frozen=True)
class Receipt:
    supplier: str
    batch_id: str
    digest: str
    part_count: int
    row_count: int
    pieces: int


class BatchConflict(ValueError):
    """A different batch already owns this supplier's batch ID."""


def _identifier(value):
    if type(value) is not str or not value.strip():
        raise ValueError("expected a nonempty text identifier")
    return value


def _parts(entries):
    # Do not convert an upload list to a dict before checking for duplicate part IDs.
    result = {}
    for entry in entries:
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise ValueError("expected (part ID, value) pairs")
        part_id, value = entry
        _identifier(part_id)
        if part_id in result:
            raise ValueError("duplicate part ID")
        result[part_id] = value
    if not result:
        raise ValueError("empty batch")
    return result


def _receipt(db, supplier, batch_id):
    row = db.execute(
        "SELECT supplier, batch_id, digest, part_count, row_count, pieces "
        "FROM shipment_batch WHERE supplier=? AND batch_id=?", (supplier, batch_id)
    ).fetchone()
    return Receipt(*row) if row is not None else None


def lookup(path: Path, supplier: str, batch_id: str) -> Optional[Receipt]:
    """Query a committed receipt without re-uploading or creating a database."""
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        return _receipt(db, _identifier(supplier), _identifier(batch_id))


def register(path: Path, supplier: str, batch_id: str, uploads, manifest, *,
             timeout: float = 2.0) -> tuple[Receipt, bool]:
    """Return (receipt, replayed). Caller supplies authorized scope and a frozen plan.

    uploads: (part_id, staged Path) pairs. manifest: (part_id, [(text ID, pieces), ...]) pairs.
    """
    _identifier(supplier)
    _identifier(batch_id)
    files, plan = _parts(uploads), _parts(manifest)
    if files.keys() != plan.keys():
        raise ValueError("part set differs from manifest")

    # Finish all XLSX I/O before taking SQLite's single writer slot.
    parts = {}
    for part in sorted(plan):
        if not isinstance(files[part], Path):
            raise ValueError("expected a staged workbook path")
        try:
            rows = read_verified_shipments(files[part], plan[part])
        except (ValueError, KeyError) as exc:
            raise ValueError(f"part {part}: {exc}") from exc
        if not rows:
            raise ValueError(f"part {part}: empty shipment list")
        parts[part] = rows

    # Parts were inserted in sorted ID order. Row order does not affect the digest.
    canonical = [(part, sorted(rows)) for part, rows in parts.items()]
    raw = json.dumps(["shipment-v1", canonical], separators=(",", ":")).encode("utf-8")
    pieces = sum(count for rows in parts.values() for _, count in rows)
    if pieces > 2**63 - 1:
        raise ValueError("batch quantity exceeds SQLite INTEGER")
    receipt = Receipt(supplier, batch_id, sha256(raw).hexdigest(), len(parts),
                      sum(map(len, parts.values())), pieces)

    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True,
                                 timeout=timeout, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            old = _receipt(db, supplier, batch_id)
            if old is not None:
                if old != receipt:
                    raise BatchConflict("same batch ID with different shipment content")
                db.commit()
                return old, True

            db.execute("INSERT INTO shipment_batch "
                       "(supplier, batch_id, digest, part_count, row_count, pieces) "
                       "VALUES (?, ?, ?, ?, ?, ?)",
                       (supplier, batch_id, receipt.digest, receipt.part_count,
                        receipt.row_count, receipt.pieces))
            db.executemany(
                "INSERT INTO shipment_entry "
                "(supplier, batch_id, part_id, ordinal, shipment_id, quantity) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ((supplier, batch_id, part, i, identity, quantity)
                 for part, rows in parts.items()
                 for i, (identity, quantity) in enumerate(rows, 1)),
            )
            db.commit()
            return receipt, False
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
