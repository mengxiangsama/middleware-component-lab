"""The shell runs each phase in a separate interpreter against one temporary database."""
import sys
from pathlib import Path

import duckdb

from history import ingest, report


def window(name):
    return [root / (name + ".jsonl.window") / file
            for file in ("history.2.jsonl", "history.1.jsonl", "active.jsonl")]


if not __debug__:
    raise RuntimeError("enable assertions")
root, phase = Path(sys.argv[1]), sys.argv[2]
original, retry = window("replay"), window("conflict")
pending = [("E1", "O42", "1", "PENDING", False), ("E2", "O42", "2", "PENDING", False)]
before = pending + [("E3", "O42", "3", "SHIPPED", False)]
after = pending + [("E3", "O42", "3", status, True) for status in ("PENDING", "SHIPPED")]
with duckdb.connect(str(root / "events.duckdb")) as db:
    if phase == "initial":
        ingest(db, original)
        assert report(db) == before
        print("DuckDB", duckdb.__version__)
    elif phase == "retry":
        assert report(db) == before
        ingest(db, original[::-1])
        assert report(db) == before
    elif phase == "rollback":
        try:
            ingest(db, [retry[-1], root / "events.jsonl"])
        except ValueError as exc:
            assert str(exc) == "incomplete event identity"
        else:
            raise AssertionError("missing identity must abort the batch")
        assert report(db) == before
    elif phase == "conflict":
        assert report(db) == before
        ingest(db, retry)
        assert report(db) == after
        ingest(db, original)
        assert report(db) == after
        print("restart + reverse replay + failed batch: accepted=3 shipped=1")
        print("late conflict + original replay: accepted=2 shipped=0 review=E3 variants=2")
    else:
        raise ValueError("unknown phase")
