"""Verify rollback, delayed revisions and a two-connection race on a real database."""
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from ingest import PatchConflict, apply_batch
from verify import SCHEMA, SQL, check


def snapshot(path):
    with duckdb.connect(str(path)) as reader:
        states = {row[0]: row[1:5] for row in reader.execute(SQL).fetchall()}
        events = reader.execute(
            "SELECT order_id, revision, payload::VARCHAR FROM patches ORDER BY 1,2"
        ).fetchall()
        return states, events


def rejected(path, rows, error):
    before = snapshot(path)
    try:
        apply_batch(path, rows)
    except error:
        check(snapshot(path) == before, "failed batch changed state or history")
    else:
        raise AssertionError("accepted a rejected batch")


def run(path):
    with duckdb.connect(str(path)) as db:
        db.execute(SCHEMA)
        db.execute("INSERT INTO orders VALUES ('A'), ('B')")

    initial = [("A", 1, '{"tracking":"000021"}'), ("B", 1, '{"tracking":"000071"}')]
    check(apply_batch(path, initial) == (2, 0), "initial import")
    other = ("B", 2, '{"tracking":"000082"}')
    for payload in (
        '{"tracking":"000021","tracking":null}',
        '{"tracking":null,"tracking":"000021"}',
        r'{"tracking":"000021","\u0074racking":null}',
        '{"tracking":"000021","tracking":42}',
        '{"tracking":""}', '{"tracking":42}', '{"tracking":false}',
        '{"tracking":" 000021"}', '{"tracking":null,}', 'null',
    ):
        rejected(path, [other, ("A", 3, payload)], ValueError)
    rejected(path, [other, ("A", True, '{}')], ValueError)
    rejected(path, [other, ("missing", 3, '{}')], duckdb.ConstraintException)
    check(snapshot(path)[1] == initial, "a rejected batch leaked rows")
    print("rollback: rejected duplicate names, malformed values and unknown order; A=000021 B=000071")

    # A later note arrives first. Revision 2 is even later, but older than the clear.
    clear = ("A", 3, r'{ "\u0074racking": null }')
    note = ("A", 4, '{"note":"reprinted"}')
    corrected = [other, note, clear]
    check(apply_batch(path, corrected) == (3, 0), "corrected batch")
    check(apply_batch(path, reversed(corrected)) == (0, 3), "retry after missing receipt")
    older = ("A", 2, '{"tracking":"000022"}')
    check(apply_batch(path, [older, older]) == (1, 1), "late duplicate")
    states, events = snapshot(path)
    check(states == {"A": (4, 3, None, "CLEARED"), "B": (2, 2, "000082", "CURRENT")}, states)
    check(len(events) == 6 and clear in events, "original text lost")
    update_b = ("B", 3, '{"tracking":"000083"}')
    rejected(path, [update_b, ("A", 3, '{"tracking":null}')], PatchConflict)
    rejected(path, [update_b, ("A", 3, '{"tracking":"000021"}')], PatchConflict)
    print("reopen: A=4/3/CLEARED B=2/2/000082 retry=0+3 late=1+1 rows=6")

    assign = ("A", 5, '{"tracking":"000073"}')
    check(apply_batch(path, [assign]) == (1, 0), "reissue")
    winner = ("A", 6, '{"tracking":null}')
    stale = ("A", 6, '{"tracking":"000074"}')

    def overlapping_writes():
        yield update_b
        yield stale
        # Both rows are staged on the first connection. Commit a different A/6
        # on a second connection before the first can commit its batch.
        current, history = snapshot(path)
        check(current["A"][2] == "000073" and current["B"][2] == "000082", current)
        check(stale not in history and update_b not in history, "dirty read")
        check(apply_batch(path, [winner]) == (1, 0), "second writer")

    try:
        apply_batch(path, overlapping_writes())
    except duckdb.TransactionException as exc:
        check("duplicate key" in str(exc).lower(), "unexpected commit error")
    else:
        raise AssertionError("both writers committed")
    states, events = snapshot(path)
    check(states == {"A": (6, 6, None, "CLEARED"), "B": (2, 2, "000082", "CURRENT")}, states)
    check(winner in events and stale not in events and update_b not in events, events)
    rejected(path, [update_b, stale], PatchConflict)
    check(apply_batch(path, [update_b, winner]) == (1, 1), "approved correction")
    states, events = snapshot(path)
    check(states == {"A": (6, 6, None, "CLEARED"), "B": (3, 3, "000083", "CURRENT")}, states)
    check(len(events) == 9, events)
    print("race: A/6 clear won; losing batch rolled back B; corrected=1+1 B=000083 rows=9")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="waybill-revisions-") as directory:
        run(Path(directory) / "orders.duckdb")
