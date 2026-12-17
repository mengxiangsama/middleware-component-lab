from pathlib import Path
import signal
import sys

from closed_report import MAX_SLICE_ROWS, archive, manifest, rows
from verify_attribution import START, DAY, HALFHOUR, insert
from verify_server import main, terminate


def setup(db):
    db.query("""CREATE TABLE paid_boxes (id UInt64, shop_id UInt64, box_id UInt64,
           buyer_id UInt64, paid_ms Int64, cents UInt64, source_version UInt64)
           ENGINE=MergeTree ORDER BY (source_version, paid_ms, id)""")
    db.query("""CREATE TABLE box_views (shop_id UInt64, box_id UInt64, buyer_id UInt64,
           view_ms Int64, action String, entry String, source_version UInt64)
           ENGINE=MergeTree ORDER BY (source_version, view_ms, buyer_id)""")
    db.query("""CREATE TABLE closed_attribution (report_id UInt64, claims String, result String)
           ENGINE=MergeTree ORDER BY report_id""")


def run(db):
    setup(db)

    def pay(key, buyer, time, cents):
        return dict(id=key, shop_id=1, box_id=10, buyer_id=buyer, paid_ms=START+time, cents=cents)

    def view(buyer, time, entry):
        return dict(shop_id=1, box_id=10, buyer_id=buyer, view_ms=START+time, action="detail", entry=entry)

    def load(table, version, data):
        insert(db, table, [{**r, "source_version": version} for r in data])

    def spec(ver, data):
        return (ver, *manifest(data))

    payment = [pay(101, 41, 1000, 100), pay(102, 42, 2000, 200)]
    prior = [view(41, -1000, "search")]
    today = [view(42, 500, "home")]
    load("paid_boxes", 1, [*payment, pay(999, 49, DAY, 900)])
    load("box_views", 1, [*prior, *today, view(41, -HALFHOUR-1, "exclude")])
    # Wrong data with the same count in the relevant previous-day slice.
    load("box_views", 2, [view(99, -1000, "search")])
    partial = {"p": spec(1, payment), "v": spec(1, today)}
    assert archive(db, 1, START, partial) == ("PENDING_SCOPE", None)
    assert archive(db, 1, START, {**partial, "prev": spec(2, prior)}) == ("UNRECONCILED:prev", None)
    assert archive(db, 1, START, {**partial, "prev": (1, MAX_SLICE_ROWS + 1, "-")}) == ("SLICE_LIMIT", None)
    assert not rows(db, "SELECT report_id FROM closed_attribution")
    old_input = {**partial, "prev": spec(1, prior)}
    state, old = archive(db, 1, START, old_input)
    assert state == "ARCHIVED"
    assert [(r["order_id"], r["paid_cents"], r["credited_entry"]) for r in old] == [
        (101, 100, "search"), (102, 200, "home")]

    late = [*today, view(41, 100, "home")]
    load("box_views", 3, late)
    new_input = {**old_input, "v": spec(3, late)}
    assert archive(db, 1, START, new_input) == ("REPORT_CONFLICT", None)
    state, revised = archive(db, 2, START, new_input)
    assert state == "ARCHIVED"
    assert revised[0] == {**old[0], "credited_entry": "home", "credited_view_ms": START+100}
    assert revised[1:] == old[1:]
    assert archive(db, 1, START, old_input) == ("REPLAY", old)
    assert archive(db, 2, START, new_input) == ("REPLAY", revised)

    # Explicit seal of an empty required slice is different from omitting it.
    empty_prior = {**partial, "prev": spec(999, [])}
    state, empty = archive(db, 3, START, empty_prior)
    assert state == "ARCHIVED" and empty[0]["credited_entry"] is None and empty[0]["paid_cents"] == 100
    duplicate = [*payment, payment[0]]
    load("paid_boxes", 4, duplicate)
    assert archive(db, 4, START, {**old_input, "p": spec(4, duplicate)}) == ("DUPLICATE_PAYMENT", None)
    assert rows(db, "SELECT report_id FROM closed_attribution ORDER BY report_id") == [
        {"report_id": 1}, {"report_id": 2}, {"report_id": 3}]
    print("Missing prior half-hour and equal-count mismatched content refused; explicitly empty slice distinguished.")
    print("Both sealed reports have 2 orders / 300 cents. Order 101 search → home, original report preserved.")
    print("Same version conflict and duplicate payments rejected; exact replay did not add a report.")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=run)
