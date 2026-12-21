"""Add the three import guards to an independently reconciled offline settlement copy."""
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from award import Rejected
from settlement import HISTORY_GUARDS, setup


def schema(db):
    return {(kind, name): sql for kind, name, sql in db.execute(
        "SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*'")}


def compare_decisions(db, archive):
    """Require a separate local export ordered by (tenant, activity, period)."""
    rows = db.execute("""SELECT tenant,activity,period,request,reviewer,approved
                         FROM decision ORDER BY tenant,activity,period""")
    with closing(rows):
        for row, expected in zip_longest(rows, archive):
            if (row is None or not isinstance(expected, (list, tuple)) or len(expected) != 6
                    or any(type(n) is not int for n in expected[:3])
                    or any(type(s) is not str for s in expected[3:])
                    or row != tuple(expected)):
                raise Rejected("decision archive mismatch")


def install(path, *, archive, timeout=2):
    """Accept the pre-guard or current schema only, with matching approval evidence."""
    with TemporaryDirectory() as tmp:
        reference = Path(tmp) / "reference.sqlite"
        setup(reference)
        with closing(sqlite3.connect(reference)) as fresh:
            current = schema(fresh)
    legacy = {key: sql for key, sql in current.items()
              if not (key[0] == "trigger" and key[1] in HISTORY_GUARDS)}

    uri = Path(path).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=timeout)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            before = schema(db)
            if before != legacy and before != current:
                raise Rejected("unrecognized settlement schema")
            if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or db.execute("PRAGMA foreign_key_check").fetchall()):
                raise Rejected("invalid settlement database")
            compare_decisions(db, archive)
            if before == current:
                return "already protected"
            for ddl in HISTORY_GUARDS.values():
                db.execute(ddl)
            if schema(db) != current:
                raise Rejected("guard installation incomplete")
            return "installed"
