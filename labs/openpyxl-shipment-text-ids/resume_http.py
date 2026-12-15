"""Resume one small shipment batch across requests, one complete workbook per POST."""
from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from import_shipments import read_verified_shipments, validate_manifest
from register_batch import (BatchConflict, PendingUpload, _identifier, _parts, _receipt,
                            describe, insert_batch, write_transaction)
from shipment_http import batch_endpoint, reply


def _load(db, target, plan):
    key = (target.supplier, target.batch_id)
    saved = _receipt(db, *key)
    if saved is not None and saved != target:
        raise BatchConflict("different plan for committed batch")

    received = {}
    for part, digest, payload in db.execute(
        "SELECT part_id, plan_digest, rows_json FROM pending_shipment_part "
        "WHERE supplier=? AND batch_id=? ORDER BY part_id", key
    ):
        if saved is not None:
            raise sqlite3.DatabaseError("both pending and committed")
        if digest != target.digest:
            raise PendingUpload("restore the original plan before continuing")
        try:
            raw = json.loads(payload)
            if not isinstance(raw, list) or not all(isinstance(row, list) for row in raw):
                raise ValueError("expected rows")
            rows = [tuple(row) for row in raw]
            validate_manifest(rows)
            if part not in plan or Counter(rows) != Counter(plan[part]):
                raise ValueError("staged part no longer matches")
        except (ValueError, TypeError) as error:
            raise sqlite3.DatabaseError("invalid staged shipment rows") from error
        received[part] = rows
    return saved, received


def _progress(plan, received, receipt):
    if receipt is not None:
        return dict(state="COMMITTED", missing=[], receipt=asdict(receipt))
    return dict(state="RECEIVING" if received else "EMPTY",
                missing=sorted(plan.keys() - received.keys()), receipt=None)


def resume_app(database: Path, staging: Path, supplier: str, batch_id: str, manifest):
    """Caller binds the authorized supplier, batch ID and independent immutable manifest."""
    _identifier(supplier)
    _identifier(batch_id)
    plan = _parts((part, list(rows)) for part, rows in manifest)
    for rows in plan.values():
        validate_manifest(rows)
        if not rows:
            raise ValueError("empty planned part")
    target = describe(supplier, batch_id, plan)
    key = (supplier, batch_id)

    def fetch():
        # A single read snapshot for the receipt and all pending parts, even at handoff.
        with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=ro",
                                     uri=True, isolation_level=None, timeout=2)) as db:
            db.execute("BEGIN")
            saved, received = _load(db, target, plan)
            return reply(200, **_progress(plan, received, saved))

    def submit(uploads):
        if len(uploads) != 1 or uploads[0][0] not in plan:
            raise ValueError("expected one planned file")
        part, path = uploads[0]
        try:
            rows = read_verified_shipments(path, plan[part])
        except KeyError as error:
            raise ValueError("missing shipment worksheet") from error
        payload = json.dumps(rows, separators=(",", ":"))
        # Parse before taking the writer slot. Never return an acknowledgement before commit.
        with write_transaction(database) as db:
            saved, received = _load(db, target, plan)
            if saved is not None:
                return reply(200, replayed=True, **_progress(plan, {}, saved))
            replayed = part in received
            if not replayed:
                db.execute("INSERT INTO pending_shipment_part "
                           "(supplier,batch_id,part_id,plan_digest,rows_json) VALUES (?,?,?,?,?)",
                           (*key, part, target.digest, payload))
                received[part] = rows
            if received.keys() != plan.keys():
                return reply(202, replayed=replayed, **_progress(plan, received, None))

            # Delete is uncommitted. Any error below restores the previous partial progress.
            db.execute("DELETE FROM pending_shipment_part WHERE supplier=? AND batch_id=?", key)
            insert_batch(db, target, received)
            return reply(201, replayed=False, **_progress(plan, {}, target))

    return batch_endpoint(f"/uploads/{batch_id}", staging, fetch, submit)
