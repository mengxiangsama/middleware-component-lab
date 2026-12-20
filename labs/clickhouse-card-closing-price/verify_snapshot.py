"""Bounded date recomputation and immutable report versions on ClickHouse 22.8."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from pathlib import Path
import signal
import sys

from verify_server import main, terminate
from snapshot import Draft, Plan, capture, publish, recover

HERE = Path(__file__).resolve().parent
OPEN = date(2026, 12, 7)
CLOSE = date(2026, 12, 12)
FIRST_CUTOFF = "2026-12-13 00:00:00.000"
NEXT_CUTOFF = "2026-12-13 00:00:00.001"


def day_rows(draft, day):
    return tuple(row for row in draft.rows if row[1] == day)


@contextmanager
def refused(reason):
    try:
        yield
    except ValueError as error:
        assert reason in str(error), error
    else:
        raise AssertionError(f"expected rejection: {reason}")


def published(db, revision):
    """Raw fixture diagnostics only. Never choose the public version with MAX(publication)."""
    return db.query("""SELECT report_day,card_id,quote_state,price,quote_time_utc,quote_seq
                       FROM card_closing_snapshot WHERE publication={pub:UInt64}
                       ORDER BY report_day,card_id""", "TSVRaw", params={"pub":revision})


def check_publication(db, initial):
    plan = replace(initial.plan, revision=4)
    reviewed = Draft(plan, initial.rows)
    rows = reviewed.rows
    assert rows[6][:4] == ("2", "2026-12-08", "TODAY", "0")
    assert rows[7][:4] == ("3", "2026-12-08", "NO_QUOTE", r"\N")
    # The zero-price card is repeated in place of the unknown card. Count and sum still match.
    duplicate = rows[:7] + (rows[6],) + rows[8:]
    assert len(duplicate) == len(rows) == 30
    assert len({row[:2] for row in duplicate}) == 29
    # Same number of rows, keys and total. Even the quote identities are unchanged.
    swapped = list(rows)
    for i, j in ((5, 8), (8, 5)):
        swapped[i] = (*rows[i][:3], rows[j][3], *rows[i][4:])
    assert rows[5][3] != rows[8][3]
    for altered in (rows[:-5], duplicate, tuple(swapped)):
        with refused("reviewed rows differ"):
            publish(db, plan, Draft(plan, altered))
        assert published(db, 4) == ""
    print("PASS withheld 25/30 rows, 30 rows with 29 keys, and 30 keys with two prices swapped")

    with refused("reviewed plan changed"):
        publish(db, plan, replace(reviewed, plan=replace(plan, last=date(2026, 12, 11)), rows=rows[:-5]))
    with refused("reviewed plan changed"):
        publish(db, plan, replace(reviewed, plan=replace(plan, cutoff_utc=NEXT_CUTOFF)))
    with refused("cutoff precedes"):
        replace(plan, cutoff_utc="2026-12-12 15:59:59.999")
    edge = replace(plan, cutoff_utc="2026-12-12 16:00:00.000")
    assert capture(db, edge).rows == rows
    with refused("nonempty, unique"):
        replace(plan, cards=(1, 2, 2, 4, 5))
    assert recover(db, plan, reviewed) is None
    print("PASS refused a shorter plan, wrong cutoff, repeated card and 1 ms early close; exact close accepted")

    # The real INSERT succeeds. Only its acknowledgement is discarded by this test adapter.
    class LostReply:
        def query(self, sql, *args, **kwargs):
            result = db.query(sql, *args, **kwargs)
            if sql.startswith("INSERT INTO card_closing_snapshot"):
                raise TimeoutError("discarded acknowledgement")
            return result

    try:
        publish(LostReply(), plan, reviewed)
    except TimeoutError as error:
        assert str(error) == "discarded acknowledgement"
    else:
        raise AssertionError("expected lost acknowledgement")
    assert recover(db, plan, reviewed) == recover(db, plan, reviewed) == reviewed
    with refused("reviewed rows differ"):
        recover(db, plan, Draft(plan, tuple(swapped)))
    with refused("published revision is immutable"):
        publish(db, plan, reviewed)
    with refused("stored publication differs"):
        recover(db, edge, Draft(edge, rows))  # The values match but the saved cutoff is different.
    assert len(published(db, 4).splitlines()) == 30
    print("PASS dropped acknowledgement after INSERT; two read-only checks found 30 rows; wrong cutoff and changed review refused")

    # Seed damaged historical versions directly. Never repair an immutable version in place.
    db.query("""INSERT INTO card_closing_snapshot
                SELECT 5,received_cutoff_utc,card_id,report_day,quote_state,price,quote_time_utc,quote_seq
                FROM card_closing_snapshot WHERE publication=4 AND report_day<'2026-12-12'""")
    db.query("""INSERT INTO card_closing_snapshot
                SELECT 6,received_cutoff_utc,card_id,report_day,quote_state,price,quote_time_utc,quote_seq
                FROM card_closing_snapshot WHERE publication=4
                  AND NOT (report_day='2026-12-08' AND card_id=3)""")
    db.query("""INSERT INTO card_closing_snapshot
                SELECT 6,received_cutoff_utc,card_id,report_day,quote_state,price,quote_time_utc,quote_seq
                FROM card_closing_snapshot WHERE publication=4 AND report_day='2026-12-08' AND card_id=2""")
    totals = db.query("""SELECT publication,count(),uniqExact(tuple(report_day,card_id)),sum(price),
                                countIf(quote_state='NO_QUOTE')
                         FROM card_closing_snapshot WHERE publication IN (4,6)
                         GROUP BY publication ORDER BY publication""", "TSVRaw").splitlines()
    assert totals == ["4\t30\t30\t275.3996\t9", "6\t30\t29\t275.3996\t8"], totals
    for version, count in ((5, 25), (6, 30)):
        damaged = replace(plan, revision=version)
        with refused("stored publication differs"):
            recover(db, damaged, Draft(damaged, rows))
        with refused("published revision is immutable"):
            publish(db, damaged, Draft(damaged, rows))
        assert len(published(db, version).splitlines()) == count
    fresh = replace(plan, revision=7)
    publish(db, fresh, Draft(fresh, rows))
    assert recover(db, fresh, Draft(fresh, rows)).rows == recover(db, plan, reviewed).rows == rows
    print("PASS v4/v6 total=275.3996 each; distinct keys=30/29 unknown=9/8; v5 and v6 blocked; v7 verified")

    # The approved list is external. A truncated cards table and a matching export are both wrong.
    db.query("CREATE TABLE reduced AS cards")
    db.query("INSERT INTO reduced SELECT * FROM cards WHERE card_id!=3")
    db.query("RENAME TABLE cards TO original_cards, reduced TO cards")
    try:
        next_plan = replace(plan, revision=8)
        short = tuple(row for row in rows if row[0] != "3")
        with refused("card list differs"):
            publish(db, next_plan, Draft(next_plan, short))
        assert published(db, 8) == ""
    finally:
        db.query("RENAME TABLE cards TO reduced, original_cards TO cards")
    assert recover(db, plan, reviewed) == reviewed
    print("PASS card list and draft both missing card 3 blocked; restored list verified v4")


def exercise(db):
    db.query("CREATE TABLE cards (card_id UInt32) ENGINE=MergeTree ORDER BY card_id")
    db.query("""CREATE TABLE card_quotes (
        card_id UInt32, quote_time DateTime64(3,'UTC'), received_time DateTime64(3,'UTC'),
        quote_seq UInt64, price Decimal(12,4)
    ) ENGINE=MergeTree ORDER BY (card_id,quote_time,quote_seq)""")
    db.query((HERE/"snapshot.sql").read_text())
    db.query("INSERT INTO cards VALUES (1),(2),(3),(4),(5)")
    db.query("""INSERT INTO card_quotes VALUES
      (1,'2026-12-07 02:00:00','2026-12-07 02:00:01',1,12.3499),
      (1,'2026-12-10 16:00:00','2026-12-10 16:00:00',3,99.0000),
      (2,'2026-12-08 07:00:00','2026-12-08 07:00:01',1,0.0000),
      (4,'2026-12-08 01:00:00','2026-12-08 01:00:01',1,3.0000),
      (4,'2026-12-09 16:00:00','2026-12-09 16:00:00',3,4.0000),
      (5,'2026-12-08 14:00:00','2026-12-08 14:00:01',2,2.0000)""")
    # From the approved job, independent of the current cards table and of the candidate.
    first = Plan(1, OPEN, CLOSE, FIRST_CUTOFF, (1, 2, 3, 4, 5))
    second = replace(first, revision=2, cutoff_utc=NEXT_CUTOFF)
    initial = capture(db, first)
    stored = publish(db, first, initial)
    assert stored == initial
    old_result = published(db,1)
    assert len(old_result.splitlines()) == 30
    assert "2026-12-08\t2\tTODAY\t0\t" in old_result
    assert "2026-12-08\t3\tNO_QUOTE\t\\N\t" in old_result

    db.query("""INSERT INTO card_quotes VALUES
      (1,'2026-12-08 09:00:00','2026-12-13 00:00:00',2,11.5000),
      (4,'2026-12-08 05:00:00','2026-12-13 00:00:00',2,3.0000),
      (5,'2026-12-08 03:00:00','2026-12-13 00:00:00',1,1.0000)""")
    assert capture(db, first) == initial
    revised = capture(db, second)
    publish(db, second, revised)
    second_result = published(db,2)
    assert published(db,1) == old_result
    with refused("published revision is immutable"):
        publish(db, replace(second, revision=1), revised)
    assert len(published(db,2).splitlines()) == 30
    assert db.query("SELECT publication,count() FROM card_closing_snapshot GROUP BY publication ORDER BY publication",
                    "TSVRaw").splitlines() == ["1\t30", "2\t30"]
    diff = db.query((HERE/"snapshot-diff.sql").read_text(), "TSVRaw",
                    params={"previous":1,"current":2}).splitlines()
    assert diff == [
        "2026-12-08\t1\tCARRIED\tTODAY\t12.3499\t11.5\t1\t2",
        "2026-12-08\t4\tTODAY\tTODAY\t3\t3\t1\t2",
        "2026-12-09\t1\tCARRIED\tCARRIED\t12.3499\t11.5\t1\t2",
        "2026-12-09\t4\tCARRIED\tCARRIED\t3\t3\t1\t2",
        "2026-12-10\t1\tCARRIED\tCARRIED\t12.3499\t11.5\t1\t2",
    ], diff
    # Same key/same price replays harmlessly. The differing price arrives 1 ms later.
    after_conflict = "2026-12-13 00:00:00.002"
    db.query("""INSERT INTO card_quotes VALUES
      (1,'2026-12-08 09:00:00','2026-12-13 00:00:00',2,11.5000),
      (1,'2026-12-08 09:00:00','2026-12-13 00:00:00.001',2,19.2500)""")
    assert capture(db, second) == revised
    query = (HERE/"closing-price.sql").read_text()
    bad = db.query(query, "TSVRaw", params={
        "report_day": "2026-12-08", "known_before_utc": after_conflict,
    }).splitlines()[0].split("\t")
    assert bad == ["1","2026-12-08","QUOTE_CONFLICT",r"\N","2026-12-08 09:00:00.000","2"], bad
    conflict = replace(first, revision=3, cutoff_utc=after_conflict)
    unaffected = capture(db, replace(conflict, first=date(2026, 12, 11)))
    assert day_rows(unaffected, "2026-12-11") == day_rows(revised, "2026-12-11")
    with refused("conflicting closing quote on 2026-12-08: cards 1"):
        capture(db, conflict)
    with refused("conflicting closing quote on 2026-12-08: cards 1"):
        publish(db, conflict, Draft(conflict, (tuple(bad),)))
    assert published(db,3) == ""
    assert published(db,2) == second_result
    assert published(db,1) == old_result
    assert len(published(db,2).splitlines()) == 30
    print("same-key replay accepted; later price conflict exposes key but no price; version 3 withheld")

    # Trusted upstream correction is a new sequence; the old conflict remains in raw data.
    db.query("""INSERT INTO card_quotes VALUES
      (1,'2026-12-08 09:00:00','2026-12-13 00:00:00.002',3,10.2500)""")
    repaired_cutoff = "2026-12-13 00:00:00.003"
    third = replace(conflict, cutoff_utc=repaired_cutoff)
    repaired = capture(db, third)
    assert day_rows(repaired, "2026-12-08")[0][2:] == ("TODAY", "10.25", "2026-12-08 09:00:00.000", "3")
    assert day_rows(repaired, "2026-12-11") == day_rows(revised, "2026-12-11")
    publish(db, third, repaired)
    assert len(published(db,3).splitlines()) == 30 and published(db,1) == old_result
    assert published(db,2) == second_result
    print("trusted sequence 3: 10.25; next-day winner unchanged; verified version 3 published")
    print("v1 and v2 kept at 30 rows each; old cutoff reproduces v1, duplicate version refused")
    print("card 1 changed Dec 08–10 only; midnight Dec 11 new quote already covers later days")
    print("card 4 same price but newer quote identity on Dec 08–09; earlier quote card 5 no change; zero and unknown preserved")
    check_publication(db, initial)
    assert published(db, 1) == old_result and published(db, 2) == second_result


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep checks enabled")
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
