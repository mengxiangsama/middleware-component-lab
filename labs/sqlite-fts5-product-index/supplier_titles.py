"""Keep independent supplier revisions. Only an approved owner supplies the searchable title."""
from dataclasses import dataclass
from pathlib import Path

from product_titles import CHECK, validate_id, write_batch
from versioned_titles import BaselineMismatch, VersionConflict, group_events


SCHEMA = Path(__file__).with_name("supplier_titles.sql").read_text(encoding="utf-8")


class ReviewChanged(ValueError):
    """Review the product again. Never substitute a new candidate on an old approval."""


def require_fk(db):
    if db.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise ValueError("enable foreign_keys on each idle connection before use")


def initialize_suppliers(db, snapshot, owners):
    """Offline cutover. Require all sources, including deletions, and one owner per product."""
    require_fk(db)
    with write_batch(db):
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='product_title_versions'").fetchone():
            raise ValueError("choose one import mode on a clean baseline")
        for statement in SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)
        for pid, supplier, revision, action, title in snapshot:
            validate_id(supplier)
            group_events([(pid, revision, action, title)])
            db.execute("INSERT INTO supplier_titles VALUES (?,?,?,?)", (pid, supplier, revision, title))
        for pid, supplier in owners:
            validate_id(pid)
            validate_id(supplier)
            db.execute("INSERT INTO title_owners VALUES (?,?,1)", (pid, supplier))
        if db.execute("SELECT product_id FROM supplier_titles EXCEPT SELECT product_id FROM title_owners").fetchone():
            raise BaselineMismatch("missing owner")
        _check_visible(db)
        _guards(db, install=True)


# A supplier can publish only through the product's current owner. Check the
# final row after INSERT (including automatic rowids), and reject replacement
# before SQLite can implicitly delete a live row without updating FTS5.
_LIVE = """EXISTS (
    SELECT 1 FROM title_owners o JOIN supplier_titles s USING(product_id,supplier)
    WHERE o.product_id=NEW.id AND s.title IS NOT NULL AND s.title=NEW.title COLLATE BINARY
)"""
_REMOVED = """EXISTS (
    SELECT 1 FROM title_owners o JOIN supplier_titles s USING(product_id,supplier)
    WHERE o.product_id=OLD.id AND s.title IS NULL
)"""
_RULES = {
    "replacement": ("BEFORE INSERT", "NOT EXISTS (SELECT 1 FROM products WHERE id=NEW.id)"),
    "insert": ("AFTER INSERT", _LIVE),
    "update": ("AFTER UPDATE", "OLD.id=NEW.id AND " + _LIVE),
    "delete": ("AFTER DELETE", _REMOVED),
}


def _guards(db, *, install=False):
    for label, (event, allowed) in _RULES.items():
        name = "supplier_guard_" + label
        sql = f"""CREATE TRIGGER {name} {event} ON products
WHEN NOT ({allowed})
BEGIN
    SELECT RAISE(ABORT, 'product differs from supplier authority');
END"""
        stored = db.execute(
            "SELECT sql FROM main.sqlite_schema WHERE type='trigger' AND name=? COLLATE NOCASE",
            (name,),
        ).fetchone()
        if stored is None and install:
            db.execute(sql)
        elif stored != (sql,):
            raise BaselineMismatch(f"missing or altered supplier trigger: {name}")


def upgrade_suppliers(db, snapshot, assignments):
    """Offline, with a trusted complete source snapshot and (product, owner, generation) triples."""
    require_fk(db)
    with write_batch(db):
        expected = []
        for pid, supplier, revision, action, title in snapshot:
            validate_id(supplier)
            group_events([(pid, revision, action, title)])
            expected.append((pid, supplier, revision, title))
        owners = []
        for pid, supplier, generation in assignments:
            for value in (pid, supplier, generation):
                validate_id(value)
            owners.append((pid, supplier, generation))

        sources = db.execute("""SELECT product_id,supplier,revision,title FROM supplier_titles
                                ORDER BY product_id,supplier""").fetchall()
        current = db.execute("""SELECT product_id,supplier,generation FROM title_owners
                                ORDER BY product_id""").fetchall()
        if (sources != sorted(expected, key=lambda row: row[:2]) or current != sorted(owners)
                or {s[0] for s in sources} != {o[0] for o in current}
                or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise BaselineMismatch("verify all supplier states, deletions and owner generations")
        _check_visible(db)
        _guards(db, install=True)


def _check_visible(db):
    visible = db.execute("""SELECT s.product_id,s.title FROM supplier_titles s
                            JOIN title_owners o USING(product_id,supplier)
                            WHERE s.title IS NOT NULL ORDER BY s.product_id""").fetchall()
    if visible != db.execute("SELECT id,title FROM products ORDER BY id").fetchall():
        raise BaselineMismatch("check the source mapping and active titles")
    db.execute(CHECK)


def _project(db, pid, title):
    if title is None:
        db.execute("DELETE FROM products WHERE id=?", (pid,))
    elif db.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
        db.execute("UPDATE products SET title=? WHERE id=? AND title IS NOT ?", (title, pid, title))
    else:
        db.execute("INSERT INTO products(id,title) VALUES (?,?)", (pid, title))


def _pair(db, pid, supplier):
    """Read owner, requested supplier and actual visible title in one statement."""
    row = db.execute("""
        SELECT o.generation,o.supplier,a.revision,a.title,b.revision,b.title,p.title
        FROM title_owners o
        JOIN supplier_titles a USING(product_id,supplier)
        JOIN supplier_titles b ON b.product_id=o.product_id AND b.supplier=?
        LEFT JOIN products p ON p.id=o.product_id
        WHERE o.product_id=?
    """, (supplier, pid)).fetchone()
    if not row:
        raise ValueError("unknown product or unregistered supplier")
    if row[3] != row[6]:
        raise BaselineMismatch(pid)
    return row[:6]


def import_supplier(db, supplier, events):
    """One authenticated source per batch. Accept complete states, never deltas."""
    require_fk(db)
    validate_id(supplier)
    grouped = group_events(events)
    results = {}
    with write_batch(db):
        _guards(db)
        for pid, states in grouped.items():
            _, owner, _, _, current, title = _pair(db, pid, supplier)
            if current in states and states[current] != title:
                raise VersionConflict((pid, supplier, current))
            revision = max(states)
            if revision <= current:
                results[pid] = "REPLAY" if revision == current else "STALE"
                continue
            incoming = states[revision]
            db.execute("""UPDATE supplier_titles SET revision=?,title=?
                          WHERE product_id=? AND supplier=?""", (revision, incoming, pid, supplier))
            if supplier == owner:
                _project(db, pid, incoming)
                results[pid] = "OWNER"
            else:
                results[pid] = "CANDIDATE"
    return results


@dataclass(frozen=True)
class Review:
    product_id: int
    candidate: int
    generation: int
    owner: int
    owner_revision: int
    owner_title: str | None
    candidate_revision: int
    candidate_title: str


def preview(db, pid, candidate):
    """The approval service retains this exact review, not just the proposed supplier ID."""
    require_fk(db)
    validate_id(pid)
    validate_id(candidate)
    pair = _pair(db, pid, candidate)
    if pair[1] == candidate or pair[5] is None:
        raise ReviewChanged("requires a different supplier with a live title")
    return Review(pid, candidate, *pair)


def transfer(db, approved):
    """Called after authorization with a trusted review. A repeated approval is stale."""
    with write_batch(db):
        _guards(db)
        pid, candidate = approved.product_id, approved.candidate
        actual = preview(db, pid, candidate)
        if actual != approved:
            raise ReviewChanged(pid)
        db.execute("""UPDATE title_owners SET supplier=?,generation=generation+1
                      WHERE product_id=?""", (candidate, pid))
        _project(db, pid, actual.candidate_title)
    return actual.generation + 1
