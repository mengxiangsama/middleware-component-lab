"""One bounded pass by an existing scheduler. Use independent, immutable manifests."""
from contextlib import closing
from dataclasses import dataclass
import sqlite3

from cancel_upload import close_if_due
from register_batch import BatchConflict, cancellation, write_transaction
from resume_http import _load, _plan


@dataclass(frozen=True)
class SweepPage:
    results: dict
    next_cursor: tuple | None


def _due_page(database, limit, after):
    """No write lock while looking up the original plans. Include ties in the cursor."""
    if type(limit) is not int or limit < 1:
        raise ValueError("positive limit required")
    if after is not None and (not isinstance(after, tuple) or len(after) != 3
                              or type(after[0]) is not int or not all(type(x) is str for x in after[1:])):
        raise ValueError("expected (expires_ms, supplier, batch_id)")
    sql = "SELECT expires_ms,supplier,batch_id,plan_digest FROM shipment_expiry_due"
    if after is not None:
        sql += " WHERE (expires_ms,supplier,batch_id) > (?,?,?)"
    sql += " ORDER BY expires_ms,supplier,batch_id LIMIT ?"
    with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("SELECT now_ms FROM shipment_expiry_time").fetchone()[0] is None:
            raise sqlite3.DatabaseError("expiry clock unavailable")
        return db.execute(sql, (after or ()) + (limit,)).fetchall()


def expire_one(database, candidate, manifest):
    supplier, batch_id, digest = candidate
    plan, target = _plan(supplier, batch_id, manifest)
    if target.digest != digest:
        raise BatchConflict("retrieve the original upload plan")
    with write_transaction(database) as db:
        if cancellation(db, target, required=True) is not None:
            return "CANCELLED"
        saved, received = _load(db, target, plan)
        if saved is not None:
            return "COMMITTED"
        return "EXPIRED" if close_if_due(db, target, received) else "NOT_DUE"


def sweep_once(database, resolve_manifest, limit=50, *, after=None):
    rows = _due_page(database, limit, after)
    results = {}
    for row in rows:
        key = row[1:]
        try:
            manifest = resolve_manifest(*key)
            results[key] = expire_one(database, key, manifest) if manifest is not None else "CHECK_PLAN"
        except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
            # Never delete unverifiable rows. Alert and retry from the beginning on the next pass.
            results[key] = "CHECK_PLAN_OR_STORAGE"
    return SweepPage(results, rows[-1][:3] if len(rows) == limit else None)
