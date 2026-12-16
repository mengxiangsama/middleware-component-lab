"""Move one explicitly selected cancellation to same-database cold history."""
import sqlite3

from register_batch import write_transaction


def archive_cancel(path, supplier, batch_id):
    key = supplier, batch_id
    with write_transaction(path) as db:
        state = db.execute("""
            SELECT EXISTS(SELECT 1 FROM cancelled_shipment_upload WHERE supplier=? AND batch_id=?),
                   EXISTS(SELECT 1 FROM archived_shipment_cancellation WHERE supplier=? AND batch_id=?)
        """, key + key).fetchone()
        if state == (0, 1):
            return "REPLAY"
        if state != (1, 0):
            raise ValueError("not a unique live cancellation")
        db.execute("""
            INSERT INTO archived_shipment_cancellation
            SELECT supplier,batch_id,plan_digest,progress_version,removed_parts
            FROM cancelled_shipment_upload WHERE supplier=? AND batch_id=?
        """, key)
        if db.execute("DELETE FROM cancelled_shipment_upload WHERE supplier=? AND batch_id=?", key).rowcount != 1:
            raise sqlite3.DatabaseError("cancellation changed during archival")
        return "ARCHIVED"
