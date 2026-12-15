"""Attribute one committed invite spend publication to an immutable scheduler request."""
from contextlib import closing
from datetime import date
import re
from typing import NamedTuple

import pymysql

from retention import _switch_locked, head_locked, mysql_utc
from verify import execute, tx


class TaskConflict(ValueError):
    """This committed task ID belongs to another request. Do not reveal its result."""


class Publication(NamedTuple):
    version: int
    replayed: bool


def _key(scope, task_id, expected):
    inviter, month = scope
    if (type(inviter) is not int or not 0 < inviter < 2**64
            or type(month) is not date or month.day != 1
            or not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", task_id)
            or (expected is not None and (type(expected) is not int or not 0 < expected < 2**64))):
        raise ValueError("invalid publication request")
    return task_id.encode("ascii")


def _lookup(db, scope, key, expected):
    rows = execute(db, """SELECT inviter,month_start,expected_version,published_version
                          FROM spend_publication_receipt WHERE task_id=%s""", (key,))
    if not rows:
        return None
    if rows[0][:3] != (*scope, expected):
        raise TaskConflict("task ID already used with different parameters")
    return rows[0][3]


def find_publication(cfg, scope, *, task_id, expected_version):
    """Read the writer. A miss does not rule out an in-flight transaction."""
    key = _key(scope, task_id, expected_version)
    with closing(pymysql.connect(**cfg)) as db:
        # Never report another transaction's tentative receipt, even on a weak session.
        execute(db, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY")
        with tx(db):
            return _lookup(db, scope, key, expected_version)


def _attempt(db, scope, bounds, key, expected):
    # Acquire the same lock as every publisher and collector before deciding to retry.
    old = head_locked(db, scope, nowait=True)
    prior = _lookup(db, scope, key, expected)
    if prior is not None:
        return Publication(prior, True)
    new = _switch_locked(db, scope, bounds, mysql_utc, old, expected_version=expected)
    execute(db, """INSERT INTO spend_publication_receipt
                   (task_id,inviter,month_start,expected_version,published_version)
                   VALUES (%s,%s,%s,%s,%s)""", (key, *scope, expected, new))
    return Publication(new, False)


def publish_once(cfg, scope, bounds, *, task_id, expected_version):
    """Use the original task, scope and expected head on every retry. Never repoint on replay."""
    key = _key(scope, task_id, expected_version)
    with closing(pymysql.connect(**cfg)) as db:
        execute(db, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        with tx(db):
            result = _attempt(db, scope, bounds, key, expected_version)
        return result
