"""Apply complete product titles from one authoritative, per-product revision sequence."""
from pathlib import Path

from product_titles import (
    CHECK, UPSERT, has_versions, require_unmanaged_suppliers, validate_id, validate_title, write_batch,
)


SCHEMA = Path(__file__).with_name("versions.sql").read_text(encoding="utf-8")
ADVANCE = """
    INSERT INTO product_title_versions(product_id, revision, title) VALUES (?, ?, ?)
    ON CONFLICT(product_id) DO UPDATE SET revision=excluded.revision, title=excluded.title
    WHERE excluded.revision > product_title_versions.revision
"""


class VersionConflict(ValueError):
    """Two different full states claim the same product revision."""


class BaselineMismatch(ValueError):
    """The local products table disagrees with the trusted snapshot or version row."""


def group_events(rows):
    """Reject contradictions even if the batch also contains a newer revision."""
    grouped = {}
    for product_id, revision, action, title in rows:
        validate_id(product_id)
        if type(revision) is not int or not 0 < revision < 2**63:
            raise ValueError("expected a positive integer revision")
        if action == "PUT":
            validate_title(title)
        elif action != "DELETE" or title is not None:
            raise ValueError("use PUT with a full title or DELETE with None")
        states = grouped.setdefault(product_id, {})
        if revision in states and states[revision] != title:
            raise VersionConflict((product_id, revision))
        states[revision] = title
    return grouped


# ADVANCE runs before the products write. Also protect against an older job
# that still submits its cached UPSERT without checking the import mode.
_LIVE = """EXISTS (
    SELECT 1 FROM product_title_versions
    WHERE product_id=NEW.id AND title IS NOT NULL AND title=NEW.title COLLATE BINARY
)"""
_DELETED = """EXISTS (
    SELECT 1 FROM product_title_versions WHERE product_id=OLD.id AND title IS NULL
)"""


def _check_guards(db, *, install=False):
    for event, valid in (
        ("INSERT", _LIVE),
        ("UPDATE", "OLD.id = NEW.id AND " + _LIVE),
        ("DELETE", _DELETED),
    ):
        name = "title_version_" + event.lower()
        sql = f"""CREATE TRIGGER {name} AFTER {event} ON products
WHEN NOT ({valid})
BEGIN
    SELECT RAISE(ABORT, 'product differs from title version');
END"""
        stored = db.execute(
            "SELECT sql FROM main.sqlite_schema WHERE type='trigger' AND name=? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if stored is None and install:
            db.execute(sql)  # Keep each DDL statement inside the caller's transaction.
        elif stored != (sql,):
            raise BaselineMismatch(f"missing or altered trigger: {name}")


def initialize_versions(db, snapshot):
    """Install or upgrade offline. Require the exact current snapshot, including deletions."""
    grouped = group_events(snapshot)
    if any(len(states) != 1 for states in grouped.values()):
        raise ValueError("expected one starting version per product")
    rows = [(pid, rev, title) for pid, states in grouped.items() for rev, title in states.items()]
    live = {pid: title for pid, _, title in rows if title is not None}
    with write_batch(db):
        require_unmanaged_suppliers(db)
        if dict(db.execute("SELECT id,title FROM products")) != live:
            raise BaselineMismatch("verify active IDs and titles against the source")
        db.execute(CHECK)
        if has_versions(db):
            stored = db.execute(
                "SELECT product_id,revision,title FROM product_title_versions ORDER BY product_id"
            ).fetchall()
            if stored != sorted(rows):
                raise BaselineMismatch("verify current versions and deletions against the source")
        else:
            db.execute(SCHEMA)
            db.executemany(ADVANCE, rows)
        _check_guards(db, install=True)


def import_versioned_titles(db, rows):
    """Return one outcome per ID after commit. Do not use for patches or side effects."""
    grouped = group_events(rows)
    outcomes = {}
    with write_batch(db):
        require_unmanaged_suppliers(db)
        _check_guards(db)
        for pid, states in grouped.items():
            prior = db.execute(
                "SELECT revision,title FROM product_title_versions WHERE product_id=?", (pid,)
            ).fetchone()
            current, title = prior if prior else (0, None)
            actual = db.execute("SELECT title FROM products WHERE id=?", (pid,)).fetchone()
            if actual != (None if title is None else (title,)):
                raise BaselineMismatch(pid)
            if current in states and states[current] != title:
                raise VersionConflict((pid, current))

            revision = max(states)
            if revision <= current:
                outcomes[pid] = "REPLAY" if revision == current else "STALE"
                continue
            incoming = states[revision]
            # A newer identical title still raises the floor for future arrivals.
            if db.execute(ADVANCE, (pid, revision, incoming)).rowcount != 1:
                raise RuntimeError("version did not advance")
            if incoming is None:
                db.execute("DELETE FROM products WHERE id=?", (pid,))
            else:
                db.execute(UPSERT, (pid, incoming))
            outcomes[pid] = "APPLIED"
    return outcomes
