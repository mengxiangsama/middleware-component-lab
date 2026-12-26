"""Check an account against a retained Parquet extract before reporting."""
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from verify_classification import ROOT, check_scope, publish, rejects, report, rules


class Drift(ValueError):
    pass


def read_rows(db, query, args):
    result = db.execute(query, args)
    columns = [(column[0], str(column[1])) for column in result.description]
    return columns, result.fetchall()


def checked_report(db, tenant, account, version, archive, approved, *, after_check=None):
    """Trusted local per-account archive and approved map. Hook for the two-connection test."""
    check_scope(tenant, version, account)
    if not approved or any(type(k) is not int or type(v) is not bool for k, v in approved.items()):
        raise ValueError("missing or invalid approval")
    archive = archive.resolve(strict=True)
    if not archive.is_file() or any(c in str(archive) for c in "*?[]"):
        raise ValueError("one local file required")
    db.execute("BEGIN")
    try:
        saved = read_rows(db, "SELECT * FROM read_parquet(?, hive_partitioning=false) ORDER BY id",
                          [str(archive)])
        current = read_rows(db, """SELECT * FROM wallet_entry
                            WHERE tenant_id=? AND account_id=? ORDER BY id""", [tenant, account])
        if not saved[1] or current != saved:
            raise Drift("extract mismatch or empty scope")
        if rules(db, tenant, version) != sorted(approved.items()):
            raise Drift("classification mismatch")
        if after_check:
            after_check()
        result = report(db, tenant, account, version)
        db.execute("COMMIT")
        return result
    except Exception:
        db.execute("ROLLBACK")
        raise


def exercise(root):
    path = str(root / "ledger.db")
    archive = root / "statement.parquet"
    args = (7, 10, 1, archive, {4: True, 11: False})
    with duckdb.connect(path) as db:
        db.execute((ROOT / "classify.sql").read_text(encoding="utf-8"))
        fixture = (ROOT / "fixture.sql").read_text(encoding="utf-8")
        db.execute("INSERT INTO wallet_entry VALUES" + fixture.split("INSERT INTO wallet_entry VALUES", 1)[1])
        publish(db, 7, 1, [(4, True), (11, False)], args[-1])
        db.execute("""COPY (SELECT * FROM wallet_entry WHERE tenant_id=7 AND account_id=10
                    ORDER BY id DESC) TO ? (FORMAT PARQUET)""", [str(archive)])
        original = checked_report(db, *args)
        assert ("CNY", "included", 1, 500) in original
        db.execute("UPDATE wallet_entry SET id=101 WHERE id=1")
        assert report(db, 7, 10, 1) == original
        rejects(Drift, checked_report, db, *args)
        db.execute("UPDATE wallet_entry SET id=1 WHERE id=101")
        db.execute("UPDATE metric_rule SET included=true WHERE tenant_id=7 AND event_code=11")
        rejects(Drift, checked_report, db, *args)
        db.execute("UPDATE metric_rule SET included=false WHERE tenant_id=7 AND event_code=11")
        rejects(Drift, checked_report, db, 7, 11, 1, archive, args[-1])
        with duckdb.connect(path) as writer:
            def correction():
                writer.execute("UPDATE wallet_entry SET amount_minor=777 WHERE id=1")
            assert checked_report(db, *args, after_check=correction) == original
        assert ("CNY", "included", 1, 777) in report(db, 7, 10, 1)
        rejects(Drift, checked_report, db, *args)

    with duckdb.connect(path) as db:
        rejects(Drift, checked_report, db, *args)
        # Undo only the synthetic correction in this disposable copy.
        db.execute("UPDATE wallet_entry SET amount_minor=500 WHERE id=1")
        assert checked_report(db, *args) == original
        print("DuckDB", duckdb.__version__, "same-total swap=blocked rules=blocked wrong-account=blocked")
        print("snapshot=500 next=777 next-check=blocked reopen=blocked restored=500")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
