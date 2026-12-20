"""Publish a small retention matrix and its file inventory as one local commit."""
from typing import NamedTuple

from accounts import mapping_for
from load import report, validate_report
from snapshots import check_version, snapshot_rows


class Publication(NamedTuple):
    parameters: tuple
    cells: list
    inputs: list


def _parameters(db, release_id):
    if type(release_id) is not str or not release_id.strip():
        raise ValueError("invalid release id")
    # Old fixed-snapshot databases have no signup_version column.
    cursor = db.execute("SELECT * FROM publication WHERE release_id = ?", [release_id])
    row = cursor.fetchone()
    if row is None:
        return None
    fields = dict(zip((col[0] for col in cursor.description), row))
    params = tuple(fields[k] for k in ("edition", "signup_from", "signup_until", "report_day", "day_n"))
    version = fields.get("signup_version")
    return params if version is None else (*params, version)


def read_release(db, release_id):
    """Read from a fresh connection. The publisher only appends, never edits or prunes."""
    params = _parameters(db, release_id)
    if params is None:
        raise KeyError(release_id)
    cells = db.execute("""
        SELECT signup_day, target_day, status, cohort_size, observed_signups, retained, pct
        FROM published_cell WHERE release_id = ? ORDER BY position_no
    """, [release_id]).fetchall()
    inputs = db.execute("""
        SELECT visit_day, origin, row_count, digest, sealed_on, received_on
        FROM published_input WHERE release_id = ? ORDER BY visit_day, origin
    """, [release_id]).fetchall()
    return Publication(params, cells, inputs)


def _copy_inputs(db, release_id):
    db.execute("""
        INSERT INTO published_input
        SELECT p.release_id, r.visit_day, r.origin, r.row_count, r.digest,
               r.sealed_on, r.received_on
        FROM scheduled_receipt r JOIN publication p ON p.edition = r.edition
        WHERE p.release_id = ? AND r.received_on <= p.report_day
          AND EXISTS (
              SELECT 1 FROM published_cell c
              WHERE c.release_id = p.release_id AND c.target_day = r.visit_day
          )
    """, [release_id])


def publish(db, release_id, edition, start, end, today, n=30, signup_version=None):
    """Use an idle connection. Supply signup_version by name for a full snapshot.

    A retry reuses the release ID and all saved parameters. Fixed mode keeps the
    original five parameters. Versioned mode appends the registration version.
    """
    params = (edition, start, end, today, n)
    validate_report(*params)
    if signup_version is not None:
        check_version(signup_version)
        params = (*params, signup_version)
    db.execute("BEGIN")
    try:
        existing = _parameters(db, release_id)
        if existing is None:
            mapping_for(db, edition, today)  # No retroactive mapping in an earlier release.
            if signup_version is None:
                db.execute("""
                    INSERT INTO publication
                    (release_id,edition,signup_from,signup_until,report_day,day_n)
                    VALUES (?,?,?,?,?,?)
                """, [release_id, *params])
                rows = report(db, *params)
            else:
                rows = snapshot_rows(db, signup_version, edition, start, end, today, n)
                db.execute("""
                    INSERT INTO publication
                    (release_id,edition,signup_from,signup_until,report_day,day_n,signup_version)
                    VALUES (?,?,?,?,?,?,?)
                """, [release_id, *params])
            if rows:
                db.executemany("INSERT INTO published_cell VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               [(release_id, i, *row) for i, row in enumerate(rows)])
            _copy_inputs(db, release_id)
        elif existing != params:
            raise ValueError("release id already used for different parameters")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    # Treat a commit/response error as unknown. Retry on a new connection.
    db.execute("COMMIT")
    return read_release(db, release_id)
