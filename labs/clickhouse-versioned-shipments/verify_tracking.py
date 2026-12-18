"""Real ClickHouse: an explicit NULL in the latest snapshot clears tracking."""
import json
from pathlib import Path
import signal
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "clickhouse-visit-pv-uv"))
from verify_server import main, terminate

REPORT = (HERE / "current-tracking.sql").read_text()


def exercise(db):
    def rows(query):
        return [json.loads(line) for line in db.query(query, "JSONEachRow").splitlines()]

    db.query("""
        CREATE TABLE tracking_raw (
            shop UInt16, shipment String, revision UInt32,
            status String, tracking Nullable(String)
        ) ENGINE=MergeTree ORDER BY (shop,shipment,revision)
    """)
    db.query("""INSERT INTO tracking_raw VALUES
      (7,'S1',1,'BOUND','000042'),(7,'S1',2,'CLEARED',NULL),
      (7,'S1',2,'CLEARED',NULL),(7,'S1',1,'BOUND','000042'),
      (7,'S2',1,'UNASSIGNED',NULL),(8,'S1',1,'BOUND','000099')""")
    wrong, = rows("""
        SELECT argMax(status,revision) AS status, argMax(tracking,revision) AS tracking
        FROM tracking_raw WHERE shop=7 AND shipment='S1'
    """)
    assert wrong == {"status": "CLEARED", "tracking": "000042"}, wrong

    def report():
        return {(r["shop"], r["shipment"]): (r["revision"], r["status"], r["tracking"])
                for r in rows(REPORT)}

    current = report()
    assert current == {(7, "S1"): (2, "CLEARED", None),
                       (7, "S2"): (1, "UNASSIGNED", None),
                       (8, "S1"): (1, "BOUND", "000099")}, current
    print("scalar argMax resurrects 000042; latest tuple clears it, other shop retains 000099")
    db.query("INSERT INTO tracking_raw VALUES (7,'S1',2,'BOUND','000043')")
    conflict = report()
    assert conflict[7, "S1"] == (2, "CONFLICT", None) and conflict[8, "S1"] == current[8, "S1"]
    db.query("INSERT INTO tracking_raw VALUES (7,'S1',3,'BOUND','000088')")
    assert report()[7, "S1"] == (3, "BOUND", "000088")
    assert rows("""SELECT uniqExact(tuple(status,tracking)) AS n FROM tracking_raw
        WHERE shop=7 AND shipment='S1' AND revision=2""") == [{"n": 2}]
    print("same latest revision conflict withholds the number; authorized new revision returns 000088")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O.")
    signal.signal(signal.SIGTERM, terminate)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
