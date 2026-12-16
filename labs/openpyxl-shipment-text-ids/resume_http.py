"""Resume one small shipment batch across requests, one complete workbook per POST."""
from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import re
import sqlite3

from cancel_upload import cancel_pending, close_if_due, deadline, progress_version
from import_shipments import read_verified_shipments, validate_manifest
from register_batch import (BatchConflict, PendingUpload, ProgressConflict, _identifier, _parts,
                            _receipt, cancellation, describe, insert_batch, write_transaction)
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


def _plan(supplier, batch_id, manifest):
    _identifier(supplier)
    _identifier(batch_id)
    plan = _parts((part, list(rows)) for part, rows in manifest)
    for rows in plan.values():
        validate_manifest(rows)
        if not rows:
            raise ValueError("empty planned part")
    target = describe(supplier, batch_id, plan)
    return plan, target


def resume_app(database: Path, staging: Path, supplier: str, batch_id: str, manifest, *,
               allow_cancel=False):
    """Caller binds the authorized supplier, batch ID and independent immutable manifest."""
    if type(allow_cancel) is not bool:
        raise ValueError("expected an explicit cancellation permission")
    plan, target = _plan(supplier, batch_id, manifest)
    key = (supplier, batch_id)

    def fetch():
        # A single read snapshot for the receipt and all pending parts, even at handoff.
        with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=ro",
                                     uri=True, isolation_level=None, timeout=2)) as db:
            db.execute("BEGIN")
            prior = cancellation(db, target, required=allow_cancel)
            if prior is not None:
                return reply(200, state="CANCELLED", receipt=None, missing=[], removed_parts=prior[1])
            saved, received = _load(db, target, plan)
            result = _progress(plan, received, saved)
            clock = deadline(db, target)
            if clock is not None:
                result.update(expires_ms=clock[0], expired=clock[1])
            if allow_cancel and received:
                result["version"] = progress_version(target, received)
            return reply(200, **result)

    def cancel(version):
        if not re.fullmatch("[0-9a-f]{64}", version):
            return reply(400, error="expected X-Upload-Version from GET")
        with write_transaction(database) as db:
            prior = cancellation(db, target, required=True)
            if prior is not None:
                if prior[0] != version:
                    raise ProgressConflict("different version already cancelled")
                removed = prior[1]
            else:
                saved, received = _load(db, target, plan)
                if saved is not None:
                    raise ProgressConflict("batch already committed")
                removed = cancel_pending(db, target, received, version)
            return reply(200, state="CANCELLED", receipt=None, missing=[],
                         removed_parts=removed, replayed=prior is not None)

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
            if cancellation(db, target, required=allow_cancel) is not None:
                return reply(409, error="upload cancelled")
            saved, received = _load(db, target, plan)
            if saved is not None:
                return reply(200, replayed=True, **_progress(plan, {}, saved))
            # Return normally so the automatic cancellation commits with its cleanup.
            if close_if_due(db, target, received):
                return reply(409, error="upload expired")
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

    return batch_endpoint(f"/uploads/{batch_id}", staging, fetch, submit,
                          cancel=cancel if allow_cancel else None)
