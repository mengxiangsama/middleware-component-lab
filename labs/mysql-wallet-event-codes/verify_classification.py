"""Replay one frozen wallet extract under two explicit classification revisions."""
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

ROOT = Path(__file__).parent


def check_scope(tenant, version, account=0):
    for value, bits in [(tenant, 64), (account, 64), (version, 32)]:
        if type(value) is not int or not -(1 << (bits - 1)) <= value < (1 << (bits - 1)):
            raise ValueError("invalid identifier")
    if version <= 0:
        raise ValueError("invalid revision")


def rules(db, tenant, version):
    return db.execute("""
        SELECT event_code, included FROM metric_rule
        WHERE tenant_id=? AND revision=? ORDER BY event_code
    """, [tenant, version]).fetchall()


def publish(db, tenant, version, rows, approved):
    """Single writer. approved is an independent, nonempty code -> bool decision list."""
    check_scope(tenant, version)
    expected = sorted(approved.items())
    if not expected or any(type(code) is not int or type(flag) is not bool
                           for code, flag in expected):
        raise ValueError("invalid approval")
    rows = list(rows)
    if any(type(code) is not int or type(flag) is not bool for code, flag in rows):
        raise ValueError("invalid candidate")
    db.execute("BEGIN")
    try:
        prior = rules(db, tenant, version)
        if prior:
            if prior != expected or sorted(rows) != prior:
                raise ValueError("revision already used")
        else:
            for code, flag in rows:
                db.execute("INSERT INTO metric_rule VALUES (?, ?, ?, ?)",
                           [tenant, version, code, flag])
            if rules(db, tenant, version) != expected:
                raise ValueError("approval mismatch")
        db.execute("COMMIT")
        return not prior
    except Exception:
        db.execute("ROLLBACK")
        raise


def report(db, tenant, account, version):
    check_scope(tenant, version, account)
    if not rules(db, tenant, version):
        raise LookupError("no such revision for tenant")
    return db.execute("SELECT * FROM totals(?, ?, ?)", [tenant, account, version]).fetchall()


def rejects(error, fn, *args):
    try:
        fn(*args)
    except error:
        return
    raise AssertionError("unexpected acceptance")


def verify(path):
    v1, v2 = {4: True, 11: False}, {4: True, 11: True}
    with duckdb.connect(path) as db:
        db.execute((ROOT / "classify.sql").read_text(encoding="utf-8"))
        fixture = (ROOT / "fixture.sql").read_text(encoding="utf-8")
        db.execute("INSERT INTO wallet_entry VALUES" + fixture.split("INSERT INTO wallet_entry VALUES", 1)[1])
        assert publish(db, 7, 1, [(4, True), (11, False)], v1)
        rejects(ValueError, report, db, 7, 10.0, 1)
        rejects(ValueError, report, db, 7, 10, True)
        assert report(db, 7, 2**32 + 10, 1) == []
        before = report(db, 7, 10, 1)
        assert before == [("CNY", "excluded", 1, 100), ("CNY", "included", 1, 500),
                          ("CNY", "review", 1, 30), ("USD", "included", 1, 20)]
        for error, rows in [(ValueError, [(4, True)]),
                            (ValueError, [(4, True), (99, True)]),
                            (duckdb.ConstraintException, [(4, True), (4, True)])]:
            rejects(error, publish, db, 7, 2, rows, v2)
            rejects(LookupError, report, db, 7, 10, 2)
        assert publish(db, 7, 2, [(4, True), (11, True)], v2)
        rejects(LookupError, report, db, 8, 10, 2)
        assert publish(db, 8, 2, [(4, False)], {4: False})

    with duckdb.connect(path) as db:
        assert not publish(db, 7, 2, [(11, True), (4, True)], v2)
        rejects(ValueError, publish, db, 7, 1, v2.items(), v2)
        assert report(db, 7, 10, 2) == [
            ("CNY", "included", 2, 600), ("CNY", "review", 1, 30), ("USD", "included", 1, 20)]
        assert report(db, 7, 10, 1) == before
        assert report(db, 8, 10, 2) == [("CNY", "excluded", 1, 900)]
        assert report(db, 7, 11, 2) == [("CNY", "included", 1, 800)]
        print("DuckDB", duckdb.__version__, "rollback=3 replay=unchanged conflict=rejected")
        print("CNY v1=500 v2=600 reopened-v1=500 review=30 USD=20")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        verify(str(Path(tmp) / "wallet.duckdb"))
