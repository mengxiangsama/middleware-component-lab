"""Bounded date recomputation and immutable report versions on ClickHouse 22.8."""
from datetime import date, timedelta
from pathlib import Path
import signal
import sys

from verify_server import main, terminate

HERE = Path(__file__).resolve().parent
OPEN = date(2026, 12, 7)
CLOSE = date(2026, 12, 12)
FIRST_CUTOFF = "2026-12-13 00:00:00.000"
NEXT_CUTOFF = "2026-12-13 00:00:00.001"


def capture(db, start, end, cutoff):
    # Serial, bounded fixture. Cohort is frozen and facts are append-only;
    # do not use several SELECTs as one transactional snapshot of mutable data.
    days = (end-start).days+1
    if not 1 <= days <= 31:
        raise ValueError("example only supports a bounded report interval")
    captures = {}
    scope = db.query("SELECT card_id FROM cards ORDER BY card_id", "TSVRaw").splitlines()
    if not scope or len(scope) != len(set(scope)):
        raise ValueError("expect nonempty, unique, fixed report scope")
    query = (HERE/"closing-price.sql").read_text()
    for offset in range(days):
        day = (start+timedelta(days=offset)).isoformat()
        rows = [line.split("\t") for line in db.query(
            query, "TSVRaw", params={"report_day":day,"known_before_utc":cutoff}).splitlines()]
        if [row[0] for row in rows] != scope or any(row[1] != day for row in rows):
            raise ValueError("report scope changed during capture")
        captures[day] = rows
    return captures


def publish(db, revision, cutoff, captures):
    # This check is for a single local writer (not a concurrent uniqueness gate).
    if db.query("SELECT count() FROM card_closing_snapshot WHERE publication={pub:UInt64}",
                "TSVRaw", params={"pub":revision}).strip() != "0":
        raise ValueError("published revision is immutable")
    raw = "\n".join("\t".join([str(revision),cutoff,*row])
                    for rows in captures.values() for row in rows)
    # One bounded INSERT rather than visible partial inserts on each day.
    db.query("INSERT INTO card_closing_snapshot FORMAT TabSeparated\n"+raw+"\n")


def published(db, revision):
    return db.query("""SELECT report_day,card_id,quote_state,price,quote_time_utc,quote_seq
                       FROM card_closing_snapshot WHERE publication={pub:UInt64}
                       ORDER BY report_day,card_id""", "TSVRaw", params={"pub":revision})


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
    initial = capture(db,OPEN,CLOSE,FIRST_CUTOFF)
    publish(db,1,FIRST_CUTOFF,initial)
    old_result = published(db,1)
    assert len(old_result.splitlines()) == 30
    assert "2026-12-08\t2\tTODAY\t0\t" in old_result
    assert "2026-12-08\t3\tNO_QUOTE\t\\N\t" in old_result

    db.query("""INSERT INTO card_quotes VALUES
      (1,'2026-12-08 09:00:00','2026-12-13 00:00:00',2,11.5000),
      (4,'2026-12-08 05:00:00','2026-12-13 00:00:00',2,3.0000),
      (5,'2026-12-08 03:00:00','2026-12-13 00:00:00',1,1.0000)""")
    assert capture(db,OPEN,CLOSE,FIRST_CUTOFF) == initial
    revised = capture(db,OPEN,CLOSE,NEXT_CUTOFF)
    publish(db,2,NEXT_CUTOFF,revised)
    assert published(db,1) == old_result
    try:
        publish(db,1,NEXT_CUTOFF,revised)
    except ValueError as error:
        assert str(error) == "published revision is immutable"
    else:
        raise AssertionError("duplicate publication was appended")
    assert len(published(db,2).splitlines()) == 30
    assert db.query("SELECT publication,count() FROM card_closing_snapshot GROUP BY publication ORDER BY publication",
                    "TSVRaw") == "1\t30\n2\t30\n"
    diff = db.query((HERE/"snapshot-diff.sql").read_text(), "TSVRaw",
                    params={"previous":1,"current":2}).splitlines()
    assert diff == [
        "2026-12-08\t1\tCARRIED\tTODAY\t12.3499\t11.5\t1\t2",
        "2026-12-08\t4\tTODAY\tTODAY\t3\t3\t1\t2",
        "2026-12-09\t1\tCARRIED\tCARRIED\t12.3499\t11.5\t1\t2",
        "2026-12-09\t4\tCARRIED\tCARRIED\t3\t3\t1\t2",
        "2026-12-10\t1\tCARRIED\tCARRIED\t12.3499\t11.5\t1\t2",
    ], diff
    print("two publications of 30 rows; v1 kept, old cutoff reproduces v1, duplicate version refused")
    print("card 1 changed Dec 08–10 only; midnight Dec 11 new quote already covers later days")
    print("card 4 same price but newer quote identity on Dec 08–09; earlier quote card 5 no change; zero and unknown preserved")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
