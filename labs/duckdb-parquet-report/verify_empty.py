"""An approved zero-order correction must retain its version across process restarts."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from snapshot import EmptyApproval, publish


def verify(root):
    day = date(2026, 11, 24)
    store = str(root / "report.duckdb")
    old, empty, other, restored = [root / f"{n}.parquet" for n in range(4)]
    head = "SELECT revision,order_count,cents FROM order_day_head WHERE business_day=?"
    approval = EmptyApproval(day, 2)

    def reject(reason, revision, files, count, cents, seal=None):
        try:
            publish(db, day, revision, files, count, cents, empty_approval=seal)
        except ValueError as exc:
            assert reason in str(exc), exc
            return
        raise AssertionError("bad correction accepted")

    with closing(duckdb.connect(store)) as db:
        for rev, path in [(1, old), (2, other), (3, restored)]:
            db.execute(f"""COPY (SELECT DATE '2026-11-24' business_day, {rev}::BIGINT AS revision,
                        '001' order_id, 'app' channel, 700::BIGINT amount_cents) TO ? (FORMAT PARQUET)""",
                       [str(path)])
        db.execute("COPY (SELECT * FROM read_parquet(?) LIMIT 0) TO ? (FORMAT PARQUET)",
                   [str(empty), str(old)])
        assert publish(db, day, 1, [old], 1, 700) == "published"
        reject("invalid", 2, [], 0, 0, approval)
        reject("approval", 2, [empty], 0, 0)
        reject("approval", 2, [empty], 0, 0, EmptyApproval(day, 1))
        reject("approval", 2, [empty], 0, 0, EmptyApproval(day + timedelta(days=1), 2))
        reject("approval", 2, [empty], 0, 700, approval)
        reject("incomplete", 2, [other], 0, 0, approval)
        assert db.execute(head, [day]).fetchone() == (1, 1, 700)
        assert db.execute("SELECT amount_cents FROM published").fetchall() == [(700,)]
        print("missing files, wrong approval and nonempty data blocked; v1 retained 700 cents")
        assert publish(db, day, 2, [empty], 0, 0, empty_approval=approval) == "published"

    with closing(duckdb.connect(store)) as db:
        assert db.execute(head, [day]).fetchone() == (2, 0, 0)
        assert db.execute(head, [day + timedelta(days=1)]).fetchone() is None
        assert publish(db, day, 2, [empty], 0, 0, empty_approval=approval) == "replay"
        reject("stale", 1, [old], 1, 700)
        reject("conflict", 2, [other], 1, 700)
        assert db.execute("SELECT count(*) FROM published").fetchone() == (0,)
        print("reopened v2 zero; next day unpublished; replay stable; stale and conflict rejected")
        assert publish(db, day, 3, [restored], 1, 700) == "published"
        assert db.execute(head, [day]).fetchone() == (3, 1, 700)
        assert db.execute("SELECT revision,order_id FROM published").fetchall() == [(3, "001")]
        db.execute("DELETE FROM order_day_head")
        reject("disagree", 2, [empty], 0, 0, approval)
        print("v3 restored 001; missing head with existing detail blocked")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as directory:
        verify(Path(directory))
