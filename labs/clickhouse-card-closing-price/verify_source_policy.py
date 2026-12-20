"""Test source-scoped closing quote arbitration against ClickHouse 22.8."""
from pathlib import Path
import signal
import sys

from verify_server import main, terminate

HERE = Path(__file__).resolve().parent
DAY = "2026-12-10"
OLD = "2026-12-11 00:00:00.000"
NEW = "2026-12-11 00:00:00.001"
QUERY = (HERE / "source-policy.sql").read_text()


def exercise(db):
    db.query("CREATE TABLE cards (card_id UInt32) ENGINE=MergeTree ORDER BY card_id")
    db.query("""CREATE TABLE card_source_quotes (
        card_id UInt32, source Enum8('main'=1,'backup'=2),
        quote_time DateTime64(3,'UTC'), received_time DateTime64(3,'UTC'),
        quote_seq UInt64, price Decimal(12,4)
    ) ENGINE=MergeTree ORDER BY (card_id,source,quote_time,quote_seq)""")
    db.query("""CREATE TABLE intake_seal (
          business_day Date, known_cutoff DateTime64(3,'UTC'), source Enum8('main'=1,'backup'=2)
    ) ENGINE=MergeTree ORDER BY (business_day,known_cutoff,source)""")
    db.query("INSERT INTO cards VALUES (1),(2),(3),(4),(5),(6)")
    db.query("""INSERT INTO card_source_quotes VALUES
       (1,'main',  '2026-12-10 12:00:00','2026-12-10 12:00:01',7,10.25),
       (1,'backup','2026-12-10 12:00:00','2026-12-10 12:00:01',7,95),
       (1,'backup','2026-12-10 15:00:00','2026-12-10 15:00:01',99,99),
       (2,'main',  '2026-12-09 15:59:59.999','2026-12-09 16:00:00',1,21),
       (2,'backup','2026-12-08 16:00:00','2026-12-08 16:00:01',1,30),
       (3,'main',  '2026-12-10 10:00:00','2026-12-10 11:00:00',1,12),
       (3,'main',  '2026-12-10 10:00:00','2026-12-10 11:00:01',1,13),
       (3,'backup','2026-12-10 15:00:00','2026-12-10 15:00:02',55,90),
       (4,'backup','2026-12-10 11:00:00','2026-12-10 11:00:01',1,0),
       (4,'backup','2026-12-10 11:00:00','2026-12-10 11:00:03',1,0),
       (5,'backup','2026-12-08 15:59:59.999','2026-12-08 16:00:01',1,19),
       (5,'main',  '2026-12-10 16:00:00','2026-12-10 16:00:00',2,89),
       (6,'backup','2026-12-10 11:00:00','2026-12-10 11:00:01',1,8),
       (6,'backup','2026-12-10 11:00:00','2026-12-10 11:00:02',1,9)""")

    def seal(cutoff, *sources):
        db.query("INSERT INTO intake_seal VALUES " + ",".join(
            f"('{DAY}','{cutoff}','{source}')" for source in sources))

    def query(cutoff):
        raw = db.query(QUERY,"TSVRaw",params={"report_day":DAY,"known_before_utc":cutoff})
        rows = [line.split("\t") for line in raw.splitlines()]
        return {int(card):(state,price,source,seq) for card,state,price,_,seq,source in rows}

    seal(OLD,"backup")
    assert {x[0] for x in query(OLD).values()} == {"PENDING_MAIN_INTAKE"}
    print("PASS unsealed main is unknown, not permission to fall back")
    seal(OLD,"main")
    first = query(OLD)
    assert first == {
        1:("MAIN","10.25","main","7"),
        2:("BACKUP","30","backup","1"),
        3:("QUOTE_CONFLICT","\\N","main","1"),
        4:("BACKUP","0","backup","1"),
        5:("NO_FRESH_QUOTE","\\N","\\N","\\N"),
        6:("QUOTE_CONFLICT","\\N","backup","1"),
    }, first
    print("PASS main 10.25 wins over newer backup 99; stale main uses permitted backup 30")
    print("PASS chosen conflict cannot be hidden by fallback; backup zero stays 0; old/next-midnight absent")
    db.query("""INSERT INTO card_source_quotes VALUES
       (3,'main','2026-12-10 10:00:00','2026-12-11 00:00:00.000',2,12.5)""")
    seal(NEW,"main")
    newer = query(NEW)
    assert newer[3] == ("MAIN","12.5","main","2") and newer[2][0] == "PENDING_BACKUP_INTAKE"
    seal(NEW,"backup")
    assert query(NEW) == {**first,3:("MAIN","12.5","main","2")}
    assert query(OLD) == first
    print("PASS higher main sequence corrects only new cutoff; backup needs its own seal")
    print("ClickHouse",db.query("SELECT version()","TSVRaw").strip())


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep checks enabled")
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,terminate)
    main(Path(sys.argv[1]),Path(sys.argv[2]),exercise=exercise)
