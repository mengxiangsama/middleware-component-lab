"""Reconcile payment identities even when daily control totals agree."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from check import LOCAL, UTC, fixed, reconciled, write


def verify(root):
    old, new, ledger = (root / name for name in ("old.parquet", "new.parquet", "ledger.parquet"))
    t = datetime(2026, 12, 21, 16, tzinfo=timezone.utc)
    a, b = ("01", t, 500), ("1", t, 500)
    write(ledger, UTC, [a, b])
    write(old, LOCAL, [("01", datetime(2026, 12, 22), 500)])
    write(new, UTC, [a])
    correct = [("2026-12-22", 2, 1000)]
    with duckdb.connect(":memory:") as db:
        assert fixed(db, old, new) == correct  # one missing and one repeated

    def reject(reason):
        try:
            reconciled(old, new, ledger)
        except ValueError as exc:
            assert str(exc) == reason, exc
        else:
            raise AssertionError("unreconciled batch accepted")

    reject("missing=1 extra=1")
    write(new, UTC, [a, b])
    reject("missing=0 extra=1")
    write(new, UTC, [("1", t.replace(second=1), 500)])
    reject("missing=1 extra=1")
    write(new, UTC, [("1", t, 501)])
    reject("missing=1 extra=1")
    write(new, UTC, [b])
    assert reconciled(old, new, ledger) == correct
    assert reconciled(old, new, ledger) == correct
    for bad in ([], [a, a], [a, (" ", t, 500)]):
        write(ledger, UTC, bad)
        reject("invalid ledger")
    print("same 2/1000: missing=1 extra=1; extra replay, time and amount drift blocked")
    print("reissued 01 and 1: 2026-12-22 2/1000 twice; invalid ledgers blocked")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    with TemporaryDirectory() as directory:
        verify(Path(directory))
