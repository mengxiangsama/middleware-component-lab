"""Keep independent supplier revisions. Only an approved owner supplies the searchable title."""
from dataclasses import dataclass
from pathlib import Path

from product_titles import CHECK, UPSERT, validate_id, write_batch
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
        visible = db.execute("""SELECT s.product_id,s.title FROM supplier_titles s
                                JOIN title_owners o USING(product_id,supplier)
                                WHERE s.title IS NOT NULL ORDER BY s.product_id""").fetchall()
        if visible != db.execute("SELECT id,title FROM products ORDER BY id").fetchall():
            raise BaselineMismatch("check the source mapping and active titles")
        db.execute(CHECK)


def _project(db, pid, title):
    if title is None:
        db.execute("DELETE FROM products WHERE id=?", (pid,))
    else:
        db.execute(UPSERT, (pid, title))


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
        pid, candidate = approved.product_id, approved.candidate
        actual = preview(db, pid, candidate)
        if actual != approved:
            raise ReviewChanged(pid)
        db.execute("""UPDATE title_owners SET supplier=?,generation=generation+1
                      WHERE product_id=?""", (candidate, pid))
        _project(db, pid, actual.candidate_title)
    return actual.generation + 1
