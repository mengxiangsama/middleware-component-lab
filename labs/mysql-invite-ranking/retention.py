"""Short, same-scope transactions protect a published invitee-list version."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pymysql

from consumption_snapshot import MAX_ROWS, SnapshotUnavailable, first_page, page, stage
from verify import execute, tx

WINDOW = timedelta(minutes=10)
LOCK_HEAD = """
    SELECT version_id FROM spend_current
    WHERE inviter=%s AND month_start=%s FOR UPDATE
"""


def head_locked(db, scope, *, nowait=False):
    rows = execute(db, LOCK_HEAD + (" NOWAIT" if nowait else ""), scope)
    if not rows:
        raise ValueError("scope has not been provisioned")
    return rows[0][0]


class VersionChanged(Exception):
    """A different version is serving this inviter and month. Reconcile before rescheduling."""


def publish_current(cfg, scope, bounds, *, expected_version):
    """Start a new transaction for one publication attempt, never join the caller's snapshot."""
    if expected_version is not None and (type(expected_version) is not int or expected_version <= 0):
        raise ValueError("expected_version must be a positive ID or None for first publication")
    with closing(pymysql.connect(**cfg)) as db:
        execute(db, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        with tx(db):
            version = _publish_locked(db, scope, bounds, mysql_utc, expected_version=expected_version)
        return version


def _publish_locked(db, scope, bounds, clock, *, expected_version):
    # Internal transaction body, also used to hold the lock across a test interleaving.
    old = head_locked(db, scope, nowait=True)
    return _switch_locked(db, scope, bounds, clock, old, expected_version=expected_version)


def _switch_locked(db, scope, bounds, clock, old, *, expected_version):
    # Caller holds the current head row and supplies the value read under that lock.
    if old != expected_version:
        raise VersionChanged("the active spend list has changed")
    with db.cursor() as cur:
        new = stage(cur, *scope, bounds, MAX_ROWS)
    execute(db, "UPDATE spend_current SET version_id=%s WHERE inviter=%s AND month_start=%s",
            (new, *scope))
    if old is not None:
        execute(db, """UPDATE spend_snapshot SET retired_at=%s
                    WHERE inviter=%s AND month_start=%s AND version_id=%s""", (clock(db), *scope, old))
    return new


def collect_locked(db, scope, candidate, clock):
    # Candidate may come from an earlier scan. Never trust it to authorize deletion.
    if head_locked(db, scope, nowait=True) == candidate:
        return "active"
    rows = execute(db, """SELECT retired_at FROM spend_snapshot
                          WHERE inviter=%s AND month_start=%s AND version_id=%s FOR UPDATE""",
                   (*scope, candidate))
    if not rows:
        return "absent"
    retired = rows[0][0]
    if retired is None or retired > clock(db) - WINDOW:
        return "keep"
    execute(db, "DELETE FROM spend_snapshot_row WHERE version_id=%s", (candidate,))
    execute(db, "DELETE FROM spend_snapshot WHERE inviter=%s AND month_start=%s AND version_id=%s",
            (*scope, candidate))
    return "deleted"


def mysql_utc(db):
    return execute(db, "SELECT UTC_TIMESTAMP(6)")[0][0]


def current(db, scope):
    return execute(db, "SELECT version_id FROM spend_current WHERE inviter=%s AND month_start=%s",
                   scope)[0][0]


def check_retention(cfg, month, bounds):
    a, empty = (1, month), (999, month)
    released = datetime(2026, 12, 15, 2, 0)
    after = released + WINDOW
    with (closing(pymysql.connect(**cfg)) as publisher,
          closing(pymysql.connect(**cfg)) as gc,
          closing(pymysql.connect(**cfg)) as reader):
        for ddl in Path(__file__).with_name("retention.sql").read_text().split(";"):
            if ddl.strip():
                execute(publisher, ddl)
        for scope in (a, empty):
            execute(publisher, "INSERT INTO spend_current VALUES (%s,%s,NULL)", scope)
        with tx(publisher):
            v1 = _publish_locked(publisher, a, bounds, mysql_utc, expected_version=None)
            v_empty = _publish_locked(publisher, empty, bounds, mysql_utc, expected_version=None)
        assert first_page(cfg, *a, size=2)[0] == v1
        original = page(cfg, *a, v1, size=2, offset=2)
        assert original[0] > 2 and original[2]
        assert page(cfg, *empty, v_empty)[0] == 0

        publisher.begin()
        draft = _publish_locked(publisher, a, bounds, lambda _: released, expected_version=v1)
        assert first_page(cfg, *a, size=2)[0] == v1
        try:
            with tx(gc):
                collect_locked(gc, a, v1, lambda _: after)
        except pymysql.err.OperationalError as error:
            assert error.args[0] == 3572, error
        else:
            raise AssertionError("collector ignored the publisher's scope lock")
        # A different scope can be checked even while this publisher holds its lock.
        with tx(gc):
            assert collect_locked(gc, empty, v_empty, lambda _: after) == "active"
        publisher.rollback()
        assert current(reader, a) == v1
        assert execute(reader, "SELECT retired_at FROM spend_snapshot WHERE version_id=%s",
                       (v1,)) == ((None,),)
        assert execute(reader, "SELECT 1 FROM spend_snapshot WHERE version_id=%s", (draft,)) == ()
        with tx(gc):
            assert collect_locked(gc, a, v1, lambda _: after) == "active"

        with tx(publisher):
            v2 = _publish_locked(publisher, a, bounds, lambda _: released, expected_version=v1)
        assert current(reader, a) == v2
        with tx(gc):
            assert collect_locked(gc, empty, v1, lambda _: after) == "absent"
            assert collect_locked(gc, a, v1, lambda _: after - timedelta(microseconds=1)) == "keep"
        assert page(cfg, *a, v1, size=2, offset=2) == original

        gc.begin()
        assert collect_locked(gc, a, v1, lambda _: after) == "deleted"
        assert page(cfg, *a, v1, size=2, offset=2) == original
        gc.rollback()
        assert page(cfg, *a, v1, size=2, offset=2) == original
        with tx(gc):
            assert collect_locked(gc, a, v1, lambda _: after) == "deleted"
        try:
            page(cfg, *a, v1, size=2, offset=2)
        except SnapshotUnavailable:
            pass
        else:
            raise AssertionError("old page unexpectedly succeeded")
        with tx(gc):
            assert collect_locked(gc, a, v1, lambda _: after) == "absent"
            assert collect_locked(gc, a, v2, lambda _: after + WINDOW) == "active"
        assert current(reader, a) == v2
        active, total, _, entries = first_page(cfg, *a, size=2)
        assert active == v2 and total == original[0] and len(entries) == 2
        assert execute(reader, "SELECT COUNT(*) FROM spend_snapshot_row WHERE version_id=%s",
                       (v1,)) == ((0,),)

        # No detail rows exist here: the scoped head itself prevents removing this empty version.
        try:
            execute(gc, "DELETE FROM spend_snapshot WHERE version_id=%s", (v_empty,))
        except pymysql.err.IntegrityError as error:
            assert error.args[0] == 1451, error
        else:
            raise AssertionError("foreign key allowed removal of the active empty version")
        assert page(cfg, *empty, v_empty)[0] == 0
        print("MySQL retention: NOWAIT 3572, independent scope, publication rollback, "
              "keep through T+10m-1us, same page through collection rollback, "
              f"delete at T+10m, old page total={original[0]} rows={len(original[2])}, "
              "old version unavailable, new/empty active versions intact (FK 1451)")
