"""Cancel only the observed, still-incomplete set of verified shipment workbooks."""
from hashlib import sha256
import json
import sqlite3

from register_batch import ProgressConflict


def progress_version(target, received):
    # Plan covers all expected rows. Reordered replays do not change the received part set.
    values = ["cancel-v1", target.supplier, target.batch_id, target.digest, sorted(received)]
    return sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def cancel_pending(db, target, received, version):
    """Caller already owns BEGIN IMMEDIATE and has revalidated all staged rows."""
    if not received or len(received) >= target.part_count or version != progress_version(target, received):
        raise ProgressConflict("the reviewed incomplete upload is no longer current")
    key = target.supplier, target.batch_id
    db.execute("""
        INSERT INTO cancelled_shipment_upload
            (supplier,batch_id,plan_digest,progress_version,removed_parts)
        VALUES (?,?,?,?,?)
    """, (*key, target.digest, version, len(received)))
    removed = db.execute("""
        DELETE FROM pending_shipment_part WHERE supplier=? AND batch_id=? AND plan_digest=?
    """, (*key, target.digest)).rowcount
    if removed != len(received):
        raise sqlite3.DatabaseError("incomplete cancellation")
    return removed


def deadline(db, target):
    """Return the stored deadline and whether it is due, within the caller's snapshot."""
    objects = dict(db.execute("SELECT name,type FROM sqlite_master WHERE name GLOB 'shipment_expiry_*'"))
    if not objects:
        return None
    expected = {"shipment_expiry_policy": "table", "shipment_expiry_deadline": "table",
                "shipment_expiry_queue": "index", "shipment_expiry_due": "view",
                "shipment_expiry_time": "view"}
    expected.update({"shipment_expiry_" + name: "trigger" for name in
                     ("start", "part", "receipt", "done", "cancel")})
    if objects != expected or db.execute("SELECT now_ms FROM shipment_expiry_time").fetchone()[0] is None:
        raise sqlite3.DatabaseError("check expiry migration and SQLite version")
    row = db.execute("""
        SELECT d.plan_digest, d.expires_ms, due.supplier IS NOT NULL
        FROM shipment_expiry_deadline d LEFT JOIN shipment_expiry_due due USING(supplier,batch_id)
        WHERE d.supplier=? AND d.batch_id=?
    """, (target.supplier, target.batch_id)).fetchone()
    if row is None:
        return None
    if row[0] != target.digest:
        raise ProgressConflict("restore the original expiry plan")
    return row[1], bool(row[2])


def close_if_due(db, target, received):
    """Called only after reloading the incomplete upload under BEGIN IMMEDIATE."""
    clock = deadline(db, target)
    if clock is None or not clock[1]:
        return False
    cancel_pending(db, target, received, progress_version(target, received))
    return True
