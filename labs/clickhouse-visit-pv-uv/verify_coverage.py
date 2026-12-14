"""Require independent upstream evidence before publishing zero days for a fixed report."""
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from verify import rows
from verify_publication import build_candidate, current, init_release, on_batch, publish_with, source
from verify_revision import ARGS, create_history, report, REPORT

CHECK = Path(__file__).with_name("coverage-check.sql").read_text()
START = date.fromisoformat(ARGS["start_day"])
END = date.fromisoformat(ARGS["end_day"])
DAYS = tuple((START + timedelta(days=i)).isoformat() for i in range((END - START).days))


@dataclass(frozen=True)
class Receipt:
    # A trusted producer seals both its full expected table and this independent header.
    batch: int
    closed_days: tuple
    versions: int


class Incomplete(Exception):
    """Leave live untouched and request a new sealed batch."""


def expected(batch):
    source(batch)  # Validate the identifier before interpolating it.
    return f"visit_release.expected_{batch}"


def check_source(db, batch, receipt):
    if (not isinstance(receipt, Receipt) or type(receipt.batch) is not int
            or receipt.batch != batch or not DAYS or receipt.closed_days != DAYS
            or type(receipt.versions) is not int or receipt.versions < 0):
        raise Incomplete("receipt")
    sql = on_batch(CHECK, batch).replace("FROM visit_expected\n", f"FROM {expected(batch)}\n")
    counts, = rows(db, sql)
    if counts["declared"] != receipt.versions:
        raise Incomplete("manifest")
    if counts["missing"] or counts["extra"]:
        raise Incomplete("difference", counts["missing"], counts["extra"])


def complete_days(db, batch, candidate):
    missing = set(DAYS) - {row["d"] for row in rows(
        db, f"SELECT report_day AS d FROM {candidate} WHERE grain='DAY'")}
    if missing:
        values = ",".join(f"({batch},'DAY','{day}',0,0,0)" for day in sorted(missing))
        db.query(f"INSERT INTO {candidate} VALUES {values}")
    data = rows(db, f"SELECT * FROM {candidate} ORDER BY grain, report_day")
    shape = [(row["batch"], row["grain"], row["report_day"]) for row in data]
    if shape != [(batch, "DAY", day) for day in DAYS] + [(batch, "PERIOD", None)]:
        raise Incomplete("calendar")
    # A member may be present on both days. Only PV and guest PV are additive.
    for key in ("pv", "guest_pv"):
        if sum(row[key] for row in data[:-1]) != data[-1][key]:
            raise Incomplete(key)


def publish_covered(db, batch, receipt):
    def prepare(connection, number):
        check_source(connection, number, receipt)
        table = build_candidate(connection, number)
        complete_days(connection, number, table)
        return table

    return publish_with(db, batch, prepare)


def fixture(db, batch, manifest, received):
    for table, values in ((expected(batch), manifest), (source(batch), received)):
        db.query(f"CREATE TABLE {table} AS visit_revision")
        if values:
            db.query(f"INSERT INTO {table} VALUES " + ",".join(values))


def reject(db, batch, receipt, *reason):
    old = current(db)
    try:
        publish_covered(db, batch, receipt)
    except Incomplete as exc:
        assert exc.args == reason, exc.args
    else:
        raise AssertionError("incomplete batch was accepted")
    assert current(db) == old


def exercise(db):
    create_history(db)
    init_release(db)
    days = ("2026-12-08", "2026-12-09")
    empty = [("DAY", days[0], 0, 0, 0), ("DAY", days[1], 0, 0, 0),
             ("PERIOD", None, 0, 0, 0)]
    fixture(db, 1, [], [])
    assert report(db, on_batch(REPORT, 1)) == [empty[-1]]
    reject(db, 1, None, "receipt")
    reject(db, 1, Receipt(2, days, 0), "receipt")
    reject(db, 1, Receipt(1, days[:1], 0), "receipt")
    reject(db, 1, Receipt(1, days, 1), "manifest")
    assert current(db) == []
    assert publish_covered(db, 1, Receipt(1, days, 0)) == ("published", [])
    assert current(db) == [(1, *row) for row in empty]
    print("PASS empty: no/wrong/partial receipt or short manifest blocked; closed zero -> 2 days + period")

    first = "(11,1,'2026-12-08 02:00:00','home',7,1)"
    guest = "(12,1,'2026-12-08 03:00:00','home',NULL,1)"
    last = "(13,1,'2026-12-09 04:00:00','home',7,1)"
    withdraw = "(13,2,'2026-12-09 04:00:00','home',7,0)"
    base = [first, guest, last]
    fixture(db, 2, base, base + [guest.replace("NULL", "0")])
    assert publish_covered(db, 2, Receipt(2, days, 3)) == ("published", [])
    old = [(2, "DAY", days[0], 2, 1, 1), (2, "DAY", days[1], 1, 0, 1),
           (2, "PERIOD", None, 3, 1, 1)]
    assert current(db) == old
    print("PASS replay: NULL/0 counted once; daily UV=1+1, period PV/guest/UV=3/1/1")

    fixture(db, 3, base, [first, guest])
    reject(db, 3, None, "receipt")
    reject(db, 3, Receipt(3, days, 3), "difference", 1, 0)
    full = base + [withdraw]
    other = "(14,1,'2026-12-09 04:00:00','orders',7,1)"
    fixture(db, 4, full, base + [other])
    assert report(db, on_batch(REPORT, 4))[-1] == ("PERIOD", None, 3, 1, 1)
    for _ in range(2):
        reject(db, 4, Receipt(4, days, 4), "difference", 1, 1)
    fixture(db, 5, full, base + [withdraw.replace(",7,0)", ",7,1)")])
    reject(db, 5, Receipt(5, days, 4), "difference", 1, 1)
    fixture(db, 6, full, full + [last.replace(",7,1)", ",8,1)")])
    assert publish_covered(db, 6, Receipt(6, days, 4)) == ("blocked", [(13, 1, 2)])
    assert current(db) == old
    print("PASS missing day, swapped withdrawal, changed payload and conflict all keep live=2")

    fixture(db, 7, full, full)
    fixed = Receipt(7, days, 4)
    assert publish_covered(db, 7, fixed) == ("published", [])
    assert publish_covered(db, 7, fixed) == ("already active", [])
    assert publish_covered(db, 2, Receipt(2, days, 3)) == ("stale", [])
    assert current(db) == [(7, "DAY", days[0], 2, 1, 1), (7, "DAY", days[1], 0, 0, 0),
                           (7, "PERIOD", None, 2, 1, 1)]
    print("PASS repaired: live=7 day 2 zero, period PV/guest/UV=2/1/1; retry and stale safe")

    cancelled = full + ["(11,2,'2026-12-08 02:00:00','home',7,0)",
                        "(12,2,'2026-12-08 03:00:00','home',NULL,0)"]
    fixture(db, 8, cancelled, [])
    assert report(db, on_batch(REPORT, 8)) == [empty[-1]]
    reject(db, 8, Receipt(8, days, 6), "difference", 6, 0)
    fixture(db, 9, cancelled, cancelled)
    assert report(db, on_batch(REPORT, 9)) == [empty[-1]]
    assert publish_covered(db, 9, Receipt(9, days, 6)) == ("published", [])
    assert current(db) == [(9, *row) for row in empty]
    print("PASS 6 missing versions keep live=7; all 3 visits withdrawn with full history -> live=9 all zero")
