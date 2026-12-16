"""Single-site recovery: keep the approval and pre-write attempts outside the restored pair."""
from contextlib import closing
import json
import sqlite3

from admission import (ACTIVE, Blocked, Conflict, approval_identity, checked_demand,
                       plan_key, prepare_plan)
from publishers import bundle_dir
from release import validate_bundle


def connect(path):
    # Never silently create an empty journal on the request path.
    return sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=3)


def initialize(path, revision, files):
    """Provision once on an empty line before any attempts. Never reset during recovery."""
    identity = approval_identity(validate_bundle(revision, dict(files)))
    with path.open("xb"):
        pass
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE approved(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)")
        db.execute("CREATE TABLE attempts(id TEXT PRIMARY KEY NOT NULL, body TEXT NOT NULL)")
        db.execute("INSERT INTO approved VALUES (1, ?)", (json.dumps(identity),))


def approved(db):
    row = db.execute("SELECT body FROM approved WHERE id=1").fetchone()
    if not row:
        raise Blocked("missing independent approval")
    return json.loads(row[0])


def advance(path, revision, files):
    """Trusted release input only. Pin before publishing. A mismatch stops new work."""
    new = approval_identity(validate_bundle(revision, dict(files)))
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = approved(db)
        if new == old:
            return
        if revision <= old["revision"]:
            raise Conflict("cannot lower or rewrite the independent approval")
        db.execute("UPDATE approved SET body=? WHERE id=1", (json.dumps(new),))


def guarded_plan(db, root, journal, attempt, outstanding):
    """An intent without an identical etcd receipt stays on hold, including after a crash."""
    key = plan_key(attempt)
    demand = checked_demand(outstanding)
    with closing(connect(journal)) as local, local:
        local.execute("BEGIN IMMEDIATE")
        row = local.execute("SELECT body FROM attempts WHERE id=?", (attempt,)).fetchone()
        _, remote = db.read(key)
        if row:
            prior = json.loads(row[0])
            if prior["demand"] != demand:
                raise Conflict("attempt reused with different demand")
            if prior != remote:
                raise Blocked("reserved attempt needs independent reconciliation")
            return prior, True
        if remote is not None:
            raise Blocked("missing local history for existing plan")

        expected = approved(local)
        mod, active = db.read(ACTIVE)
        if expected != active:
            raise Blocked("approval differs from independent release")
        result = prepare_plan(root, attempt, demand, mod, active, bundle_dir)
        local.execute("INSERT INTO attempts VALUES (?,?)", (attempt, json.dumps(result)))
        # Commit before sending. An unknown outcome must never become a fresh request.
        local.commit()

        # Serialize local approval changes through this short, bounded gateway call.
        local.execute("BEGIN IMMEDIATE")
        if approved(local) != expected:
            raise Blocked("release changed after reservation")
        written = db.mutate_if({key: result}, [(ACTIVE, mod), (key, 0)],
                               equal_values=[(ACTIVE, expected)])
        if not written:
            raise Blocked("approval or plan changed; hold the reserved attempt")
        return result, False
