from pathlib import Path
import signal
import sys

from verify_server import main, terminate


def exercise(db):
    db.query("CREATE TABLE cards (card_id UInt32) ENGINE=MergeTree ORDER BY card_id")
    db.query("""CREATE TABLE card_quotes (
        card_id UInt32, quote_time DateTime64(3, 'UTC'), received_time DateTime64(3, 'UTC'),
        quote_seq UInt64, price Decimal(12,4)
    ) ENGINE=MergeTree ORDER BY (card_id, quote_time, quote_seq)""")
    db.query("INSERT INTO cards VALUES (1), (2), (3), (4)")
    # Source sequence, not ingestion order: seq 2 wins the timestamp tie.
    db.query("""INSERT INTO card_quotes VALUES
        (1,'2026-12-08 12:00:00','2026-12-08 12:00:01',2,12.3499),
        (1,'2026-12-08 12:00:00','2026-12-08 12:00:02',1,16.0000),
        (1,'2026-12-08 08:00:00','2026-12-08 08:00:01',3,19.0000),
        (1,'2026-12-09 16:00:00','2026-12-09 16:00:00',4,99.0000),
        (2,'2026-12-09 15:59:59.999','2026-12-09 15:59:59.999',1,0.0000),
        (4,'2026-12-09 16:00:00','2026-12-09 16:00:00',1,9.0000)""")

    sql = Path(__file__).with_name("closing-price.sql").read_text()

    def report(day, known="2026-12-11 00:00:00"):
        rows = [row.split("\t") for row in db.query(
            sql, "TSVRaw", params={"report_day": day, "known_before_utc": known}).splitlines()]
        assert [row[0] for row in rows] == ["1", "2", "3", "4"], rows
        assert all(row[1] == day for row in rows), rows
        return {int(row[0]): row[2:] for row in rows}

    null = ["NO_QUOTE", r"\N", r"\N", r"\N"]
    first = report("2026-12-08")
    assert first[1] == ["TODAY", "12.3499", "2026-12-08 12:00:00.000", "2"], first
    original = report("2026-12-09")
    assert original == {
        1: ["CARRIED", "12.3499", "2026-12-08 12:00:00.000", "2"],
        2: ["TODAY", "0", "2026-12-09 15:59:59.999", "1"],
        3: null, 4: null,
    }, original
    midnight = report("2026-12-10")
    assert midnight[1] == ["TODAY", "99", "2026-12-09 16:00:00.000", "4"], midnight
    assert midnight[4] == ["TODAY", "9", "2026-12-09 16:00:00.000", "1"], midnight
    assert midnight[2] == ["CARRIED", *original[2][1:]], midnight
    # A late historical quote received exactly at the first publication cutoff.
    db.query("""INSERT INTO card_quotes VALUES
        (1,'2026-12-09 10:00:00','2026-12-10 01:00:00',5,11.5000)""")
    published_inputs = report("2026-12-09", "2026-12-10 01:00:00")
    revised = report("2026-12-09", "2026-12-10 01:00:00.001")
    assert published_inputs == original, published_inputs
    assert revised == original | {
        1: ["TODAY", "11.5", "2026-12-09 10:00:00.000", "5"]}, revised
    assert report("2026-12-10") == midnight
    print("ClickHouse", db.query("SELECT version()", "TSVRaw").strip())
    print("Beijing Dec 9:", original)
    print("Beijing Dec 10: next-midnight quote", midnight[1])
    print("Dec 9 after advancing the receive cutoff by 1 ms:", revised[1])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep checks enabled")
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
