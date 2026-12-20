"""One station on one host. Only a trusted controller may change the assignment."""
import json
from typing import NamedTuple


class Assignment(NamedTuple):
    generation: int
    worker: str
    lease: str  # Decimal string from the etcd gateway.

    def value(self):
        return json.dumps([self.generation, self.worker], separators=(",", ":"))


class Plan(NamedTuple):
    target: Assignment
    old_revision: str
    old_lease: str


SCHEMA = """
CREATE TABLE station (
    id INTEGER PRIMARY KEY CHECK(id=7),
    generation INTEGER NOT NULL CHECK(generation>0),
    worker TEXT NOT NULL, lease TEXT NOT NULL,
    phase TEXT NOT NULL CHECK(phase IN ('ACTIVE','PAUSED')),
    old_revision TEXT, old_lease TEXT,
    CHECK((phase='ACTIVE' AND old_revision IS NULL AND old_lease IS NULL) OR
          (phase='PAUSED' AND old_revision IS NOT NULL AND old_lease IS NOT NULL))
) STRICT;
CREATE TABLE packed (
    parcel TEXT PRIMARY KEY, order_id TEXT NOT NULL,
    generation INTEGER NOT NULL, worker TEXT NOT NULL
) STRICT;
"""


def freeze(db, current, revision, worker, lease):
    """The caller observed current's exact value and lease at this modification revision."""
    if (not isinstance(worker, str) or not worker.strip()
            or not isinstance(lease, str) or not lease or lease in ("0", current.lease)
            or not isinstance(revision, str) or not revision):
        raise ValueError("need a separate lease and the observed revision")
    with db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("""
            UPDATE station SET phase='PAUSED', generation=generation+1, worker=?, lease=?,
                               old_revision=?, old_lease=lease
             WHERE id=7 AND phase='ACTIVE' AND generation=? AND worker=? AND lease=?
        """, (worker, lease, revision, *current))
        return changed.rowcount == 1


def pending(db):
    row = db.execute("""SELECT generation,worker,lease,old_revision,old_lease
                         FROM station WHERE id=7 AND phase='PAUSED'""").fetchone()
    return Plan(Assignment(*row[:3]), *row[3:]) if row else None


def resume(db, is_live, publish):
    """Retry the stored comparison, never adopt a newer revision as a retry condition."""
    plan = pending(db)
    if plan is None:
        return "NO_PLAN"
    if not is_live(plan.target):
        publish(plan)  # Network errors leave the committed pause in force.
        if not is_live(plan.target):
            return "PAUSED"
    # A delayed controller cannot enable a newer plan, even with an earlier positive read.
    with db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("""
            UPDATE station SET phase='ACTIVE', old_revision=NULL, old_lease=NULL
             WHERE id=7 AND phase='PAUSED' AND generation=? AND worker=? AND lease=?
               AND old_revision=? AND old_lease=?
        """, (*plan.target, plan.old_revision, plan.old_lease))
        return "ACTIVATED" if changed.rowcount == 1 else "SUPERSEDED"


def pack(db, assigned, parcel, order_id, *, staged=lambda: None):
    """Use the assignment issued with the work. Never replace it with a fresh directory read."""
    # STRICT TEXT can still coerce a numeric input, breaking the next equality check.
    if any(not isinstance(key, str) or not key.strip() for key in (parcel, order_id)):
        raise ValueError("parcel and order ID must be nonempty strings")
    with db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute("""SELECT generation,worker,lease FROM station
                                WHERE id=7 AND phase='ACTIVE'""").fetchone()
        if (active is None or not isinstance(assigned, Assignment)
                or type(assigned.generation) is not int or active != assigned):
            return "FENCED"
        prior = db.execute("SELECT order_id FROM packed WHERE parcel=?", (parcel,)).fetchone()
        if prior:
            return "REPLAY" if prior == (order_id,) else "CONFLICT"
        db.execute("INSERT INTO packed VALUES (?,?,?,?)",
                   (parcel, order_id, assigned.generation, assigned.worker))
        staged()
        return "PACKED"
