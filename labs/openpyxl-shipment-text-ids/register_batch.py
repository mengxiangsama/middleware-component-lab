"""Register a complete small shipment batch against an independent per-part manifest."""
from contextlib import closing, contextmanager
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


class ProgressConflict(BatchConflict):
    """The operator must re-read the current upload before making a new decision."""


class UploadCancelled(BatchConflict):
    """The supplier's batch ID is permanently reserved by a cancellation."""


class PendingUpload(BatchConflict):
    """An incomplete upload has reserved this supplier and batch ID."""


def _identifier(value):
    if type(value) is not str or not value.strip():
        raise ValueError("expected a nonempty text identifier")
    return value


class ShipmentConflict(ValueError):
    """This supplier has already registered a waybill in another batch."""


# Only these private trigger errors are business conflicts. Other constraints are storage errors.
_PENDING = "shipment_batch: incomplete upload"
_OTHER_BATCH = "shipment_entry: waybill belongs to another batch"


def _install_exact(db, name, ddl):
    # This optional migration owns three schema names. Never accept a different
    # definition merely because an object with the expected name already exists.
    prior = db.execute("SELECT sql FROM sqlite_master WHERE name=? COLLATE NOCASE", (name,)).fetchall()
    if not prior:
        db.execute(ddl)
    elif prior != [(ddl,)]:
        raise sqlite3.DatabaseError(f"review schema before enabling: {name}")


def enable_single_batch(path: Path, supplier: str, *, timeout: float = 2.0) -> bool:
    """Opt in one supplier on an existing append-only batch database. Return True on first use."""
    _identifier(supplier)
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True,
                                 timeout=timeout, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            # Do not split the historical check and the policy change into two transactions.
            _install_exact(db, "shipment_owner_lookup",
                           "CREATE INDEX shipment_owner_lookup ON shipment_entry(supplier, shipment_id, batch_id)")
            conflict = db.execute("""
                SELECT 1 FROM shipment_entry WHERE supplier=?
                GROUP BY shipment_id HAVING count(DISTINCT batch_id)>1 LIMIT 1
            """, (supplier,)).fetchone()
            if conflict:
                raise ShipmentConflict("review existing cross-batch waybills before enabling")

            _install_exact(db, "single_batch_supplier",
                           "CREATE TABLE single_batch_supplier (supplier TEXT PRIMARY KEY) WITHOUT ROWID")
            _install_exact(db, "enforce_shipment_owner", f"""CREATE TRIGGER enforce_shipment_owner
                BEFORE INSERT ON shipment_entry
                WHEN EXISTS (SELECT 1 FROM single_batch_supplier WHERE supplier=NEW.supplier)
                 AND EXISTS (SELECT 1 FROM shipment_entry
                             WHERE supplier=NEW.supplier AND shipment_id=NEW.shipment_id
                               AND batch_id<>NEW.batch_id)
                BEGIN
                    SELECT RAISE(ABORT, '{_OTHER_BATCH}');
                END""")
            inserted = db.execute(
                "INSERT INTO single_batch_supplier VALUES (?) ON CONFLICT(supplier) DO NOTHING",
                (supplier,),
            ).rowcount
            db.commit()
            return inserted == 1
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise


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


def cancellation(db, target, *, required):
    """Read under the same snapshot as progress. Older databases can still serve uploads."""
    schema = dict(db.execute("""
        SELECT name, type FROM sqlite_master WHERE name IN
        ('cancelled_shipment_upload','block_cancelled_batch','block_cancelled_part',
         'archived_shipment_cancellation','shipment_cancel_all')
    """))
    if not schema and not required:
        return None
    base = {"cancelled_shipment_upload": "table", "block_cancelled_batch": "trigger",
            "block_cancelled_part": "trigger"}
    if schema == base:
        relation = "cancelled_shipment_upload"
    elif schema == base | {"archived_shipment_cancellation": "table", "shipment_cancel_all": "view"}:
        relation = "shipment_cancel_all"
    else:
        raise sqlite3.DatabaseError("check cancellation migration")
    key = target.supplier, target.batch_id
    rows = db.execute(f"""
        SELECT plan_digest, progress_version, removed_parts FROM {relation}
        WHERE supplier=? AND batch_id=? LIMIT 2
    """, key).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise sqlite3.DatabaseError("duplicate cancellation history")
    row = rows[0]
    if db.execute("""
        SELECT 1 FROM shipment_batch WHERE supplier=? AND batch_id=?
        UNION ALL SELECT 1 FROM pending_shipment_part WHERE supplier=? AND batch_id=? LIMIT 1
    """, key + key).fetchone():
        raise sqlite3.DatabaseError("conflicting upload states")
    if row[0] != target.digest:
        raise UploadCancelled("cancelled batch ID cannot be reused")
    return row[1], row[2]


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

    receipt = describe(supplier, batch_id, parts)
    with write_transaction(path, timeout) as db:
        # Protect the all-at-once API even if an old deployment lost a trigger.
        if cancellation(db, receipt, required=False) is not None:
            raise UploadCancelled("upload cancelled")
        old = _receipt(db, supplier, batch_id)
        if old is not None:
            if old != receipt:
                raise BatchConflict("same batch ID with different shipment content")
            return old, True
        insert_batch(db, receipt, parts)
        return receipt, False


def describe(supplier, batch_id, parts):
    """A semantic receipt binds the whole plan, including multiplicities and part assignment."""
    canonical = [(part, sorted(parts[part])) for part in sorted(parts)]
    raw = json.dumps(["shipment-v1", canonical], separators=(",", ":")).encode("utf-8")
    pieces = sum(count for rows in parts.values() for _, count in rows)
    if pieces > 2**63 - 1:
        raise ValueError("batch quantity exceeds SQLite INTEGER")
    return Receipt(supplier, batch_id, sha256(raw).hexdigest(), len(parts),
                   sum(map(len, parts.values())), pieces)


def insert_batch(db, receipt, parts):
    """Write verified rows in the caller's transaction. No commit here."""
    supplier, batch_id = receipt.supplier, receipt.batch_id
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


@contextmanager
def write_transaction(path, timeout=2.0):
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True,
                                 timeout=timeout, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.commit()
        except BaseException as error:
            # RAISE(ABORT) undoes one statement. Roll back the receipt and prior rows too.
            if db.in_transaction:
                db.rollback()
            if (isinstance(error, sqlite3.IntegrityError)
                    and getattr(error, "sqlite_errorname", None) == "SQLITE_CONSTRAINT_TRIGGER"):
                if error.args == (_OTHER_BATCH,):
                    raise ShipmentConflict(_OTHER_BATCH) from error
                if error.args == ("shipment upload: expired",):
                    raise ProgressConflict("upload deadline crossed") from error
                if error.args == ("shipment upload: cancelled",):
                    raise UploadCancelled("upload cancelled") from error
                if error.args == (_PENDING,):
                    raise PendingUpload(_PENDING) from error
            raise
