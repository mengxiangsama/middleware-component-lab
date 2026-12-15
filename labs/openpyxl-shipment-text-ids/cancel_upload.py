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
