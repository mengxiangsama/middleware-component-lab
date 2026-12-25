"""Small, single-store SQLite catalog. All writers use these two entry points."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3

HERE = Path(__file__).resolve().parent
AUDIT = (HERE / "audit.sql").read_text(encoding="utf-8")


@dataclass(frozen=True)
class Approval:
    base: int
    nodes: tuple       # (category_id, parent_id or None, name) for the entire approved tree
    retire: tuple      # IDs explicitly approved for removal
    moves: tuple       # (sku, old_category, binding_version, new_leaf)


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=0)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA synchronous=FULL")
    return db


def initialize(db):
    """Provision an empty file once, never as a retry or schema migration."""
    if db.in_transaction:
        raise ValueError("busy connection")
    if db.execute("PRAGMA journal_mode=WAL").fetchone() != ("wal",):
        raise ValueError("a local WAL database is required")
    db.execute((HERE / "staging.sql").read_text(encoding="utf-8"))
    db.executescript((HERE / "release.sql").read_text(encoding="utf-8"))


@contextmanager
def write(db):
    if db.in_transaction or db.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise ValueError("use an idle connection with foreign keys enabled")
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def current(db):
    return db.execute("SELECT coalesce(max(revision), 0) FROM release_receipt").fetchone()[0]


def number(value, minimum=1):
    if type(value) is not int or not minimum <= value < 2**63:
        raise ValueError("invalid integer")
    return value


def text(value):
    if type(value) is not str or not value.strip() or "\x00" in value:
        raise ValueError("invalid text")
    return value


def canonical(rows):
    nodes = {}
    for key, parent, name in rows:
        number(key)
        if key in nodes or (key == 1) != (parent is None):
            raise ValueError("duplicate ID or wrong root")
        nodes[key] = (key, None if parent is None else number(parent), text(name))
    if 1 not in nodes:
        raise ValueError("missing mall root")
    return tuple(sorted(nodes.values()))


def bind(db, base, sku, expected_version, leaf):
    """Version zero means a new SKU. Never delete or reset a binding version."""
    text(sku)
    number(expected_version, 0)
    with write(db):
        if current(db) != number(base):
            raise ValueError("stale catalog")
        exists = db.execute("""
            SELECT 1 FROM public_category c WHERE c.category_id=? AND c.category_id<>1
              AND NOT EXISTS (SELECT 1 FROM public_category p WHERE p.parent_id=c.category_id)
        """, (number(leaf),)).fetchone()
        if not exists:
            raise ValueError("not an active leaf")
        if expected_version == 0:
            db.execute("INSERT INTO sku_assignment VALUES (?,?,1)", (sku, leaf))
        else:
            changed = db.execute("""
                UPDATE sku_assignment SET category_id=?, version=version+1
                WHERE sku=? AND version=?
            """, (leaf, sku, expected_version))
            if changed.rowcount != 1:
                raise ValueError("stale binding")


def audited_paths(db, query, count):
    rows = db.execute(query, {"max_depth": 32}).fetchall()
    if len(rows) != count or any(row[1] != "valid" for row in rows):
        raise ValueError("invalid parent chain")
    return {key: (label, chain) for key, _, label, _, chain in rows}


def publish(db, request_key, approval, delivered):
    """Return the committed revision, including for a replay after a later release."""
    text(request_key)
    base = number(approval.base, 0)
    nodes = canonical(delivered)
    if nodes != canonical(approval.nodes):
        raise ValueError("delivery differs from approval")
    retire = sorted(number(key) for key in approval.retire)
    moves = sorted((text(sku), number(old), number(version), number(target))
                   for sku, old, version, target in approval.moves)
    ids = {key for key, _, _ in nodes}
    leaves = ids - {parent for _, parent, _ in nodes} - {1}
    payload = json.dumps([base, nodes, retire, moves], ensure_ascii=False, separators=(",", ":"))

    with write(db):
        prior = db.execute("""
            SELECT revision, approved_payload FROM release_receipt WHERE request_key=?
        """, (request_key,)).fetchone()
        if prior is not None:
            if prior[1] != payload:
                raise ValueError("request key conflict")
            return prior[0]
        if current(db) != base:
            raise ValueError("stale catalog")

        old_ids = {r[0] for r in db.execute("SELECT category_id FROM public_category")}
        if sorted(old_ids - ids) != retire:
            raise ValueError("retirement list mismatch")
        if any(key in ids for key, in db.execute("SELECT category_id FROM retired_category")):
            raise ValueError("retired ID reused")

        db.execute("DELETE FROM staging_category")
        db.executemany("INSERT INTO staging_category VALUES (?,?,?)", nodes)
        # Both table names are fixed here. Reuse the same recursive walk on both snapshots.
        previous = audited_paths(db, AUDIT.replace("staging_category", "public_category"), len(old_ids))
        proposed = audited_paths(db, AUDIT, len(nodes))
        # A surviving leaf can move under a different ancestor with an identical label.
        unchanged = {key for key in leaves if key in previous and previous[key][1] == proposed[key][1]}
        affected = sorted(row for row in db.execute("SELECT sku, category_id, version FROM sku_assignment")
                          if row[1] not in unchanged)
        if affected != [move[:3] for move in moves]:
            raise ValueError("reapprove affected bindings")
        if any(target not in leaves for _, _, _, target in moves):
            raise ValueError("move must target a leaf")

        revision = base + 1
        db.execute("DELETE FROM public_category")
        db.executemany("INSERT INTO public_category VALUES (?,?,?,?)",
                       [(key, parent, name, proposed[key][0]) for key, parent, name in nodes])
        db.executemany("UPDATE sku_assignment SET category_id=?, version=version+1 WHERE sku=?",
                       [(target, sku) for sku, _, _, target in moves])
        db.executemany("INSERT INTO retired_category VALUES (?,?)", [(key, revision) for key in retire])
        db.execute("INSERT INTO release_receipt VALUES (?,?,?)", (revision, request_key, payload))
        return revision
