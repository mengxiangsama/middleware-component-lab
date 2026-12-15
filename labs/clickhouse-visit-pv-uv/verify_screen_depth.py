import json
from pathlib import Path
import signal
import sys

from verify_server import main, terminate

HERE = Path(__file__).resolve().parent


def exercise(db):
    db.query("""CREATE TABLE scroll_fact (receipt UInt64, member Nullable(UInt64),
             raw_depth String, function_id UInt16, path String, occurred DateTime('UTC'))
             ENGINE=MergeTree ORDER BY receipt""")
    db.query("""INSERT INTO scroll_fact VALUES
        (1,101,'6',1009,'home','2026-12-15 00:00:00'),
        (2,101,'7',1009,'home','2026-12-15 00:01:00'),
        (2,101,'7',1009,'home','2026-12-15 00:01:00'),
        (3,102,'7',1009,'home','2026-12-15 00:02:00'),
        (4,NULL,'7',1009,'home','2026-12-15 00:03:00'),
        (4,NULL,'7',1009,'home','2026-12-15 00:03:00'),
        (5,0,'7',1009,'home','2026-12-15 00:04:00'),
        (6,101,'7',1009,'home','2026-12-15 00:05:00'),
        (7,103,'7',1013,'home','2026-12-15 00:06:00'),
        (8,104,'7',1009,'bag','2026-12-15 00:07:00'),
        (9,105,'65543',1009,'home','2026-12-15 00:08:00'),
        (10,105,'7x',1009,'home','2026-12-15 00:09:00'),
        (11,106,'7',1009,'home','2026-12-16 00:00:00')""")
    params = dict(page="home", from_utc="2026-12-15 00:00:00",
                  until_utc="2026-12-16 00:00:00", max_screen="7")
    sql = (HERE / "screen_depth.sql").read_text()

    def report(args):
        return [tuple(json.loads(s).values()) for s in db.query(sql, "JSONEachRow", params=args).splitlines()]

    rows = report(params)
    assert rows == [("OBSERVED", 6, 1, 0), ("OBSERVED", 7, 2, 2),
                    *[("REACHED", k, 2, None) for k in range(1, 8)]], rows
    assert report(params | {"page": "absent"}) == [("REACHED", k, 0, None) for k in range(1, 8)]
    # Deduping by event payload depth instead of receipt could preserve just one person.
    wrong = db.query("""SELECT uniqExact(member) FROM (
         SELECT raw_depth, min(member) AS member FROM scroll_fact
         WHERE receipt IN (2,3) GROUP BY raw_depth)""", "TSVRaw").strip()
    assert wrong == "1"
    print(f"ClickHouse {db.query('SELECT version()', 'TSVRaw').strip()}: observed 6=1, 7=2; guest at 7=2")
    print("max reported at least 6=2 and 7=2; this does not imply 2 actual screen-6 records")
    print("depth-key dedup incorrectly reports 1 at 7; exclusions and empty window checked")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
