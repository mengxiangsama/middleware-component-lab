"""Run real ClickHouse 22.8 against raw rows, a report gate and a lossy control."""
import json
from pathlib import Path
import signal
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "clickhouse-visit-pv-uv"))
from verify_server import main, terminate


def exercise(db):
    def rows(query):
        return [json.loads(line) for line in db.query(query, "JSONEachRow").splitlines()]

    def report(state, count, active, total, conflicts=()):
        result, = rows((HERE / "amount-report.sql").read_text())
        if result["total_cents"] is not None:
            result["total_cents"] = int(result["total_cents"])
        expected = dict(state=state, keys_seen=count, conflicts=len(conflicts),
                        confirmed_active=active, total_cents=total,
                        conflict_keys=list(conflicts))
        assert result == expected, result

    def insert(table, values):
        db.query(f"INSERT INTO {table} VALUES " + ",".join(str(value) for value in values))

    for statement in (HERE / "amount-audit.sql").read_text().split(";"):
        if statement.strip():
            db.query(statement)
    report("NO_INPUT", 0, 0, None)
    insert("shipment_amount_raw", [(101, "ZERO", 1, 0, 0)])
    report("READY", 1, 1, 0)

    common = [(101, "SAME", 2, 1500, 0), (101, "SAME", 2, 1500, 0),
              (101, "SAME", 1, 999, 0), (202, "SAME", 1, 800, 0),
              (101, "VOID", 1, 450, 0), (101, "VOID", 2, 0, 1)]
    insert("shipment_amount_raw", common)
    report("READY", 4, 3, 2300)
    insert("shipment_amount_raw", [(101, "SAME", 2, 1700, 0), (101, "ZERO", 1, 0, 1)])
    conflict_keys = [[101, "SAME", 2], [101, "ZERO", 1]]
    report("CONFLICT", 4, 1, None, conflict_keys)
    print("PASS exact replays total 2300; amount conflict and zero-vs-cancelled block total")

    db.query("""
        CREATE TABLE shipment_amount_lossy AS shipment_amount_raw
        ENGINE = ReplacingMergeTree(revision) ORDER BY (shop_id, shipment_no)
    """)
    db.query("INSERT INTO shipment_amount_lossy SELECT * FROM shipment_amount_raw")
    assert rows("""
        SELECT count() AS n FROM shipment_amount_lossy FINAL
        WHERE shop_id=101 AND shipment_no='SAME'
    """) == [{"n": 1}]
    db.query("OPTIMIZE TABLE shipment_amount_lossy FINAL")
    assert rows("""
        SELECT count() AS n, uniqExact(amount_cents) AS amounts FROM shipment_amount_lossy
        WHERE shop_id=101 AND shipment_no='SAME'
    """) == [{"n": 1, "amounts": 1}]
    db.query("OPTIMIZE TABLE shipment_amount_raw FINAL")
    report("CONFLICT", 4, 1, None, conflict_keys)
    print("PASS ReplacingMergeTree compaction lost conflict evidence; raw compaction retained it")

    insert("shipment_amount_raw", [(101, "SAME", 3, 1600, 0), (101, "ZERO", 2, 0, 0),
                                  (101, "SAME", 1, 900, 0)])
    report("READY", 4, 3, 2400)
    assert rows("""
        SELECT uniqExact(tuple(amount_cents,cancelled)) AS n FROM shipment_amount_raw
        WHERE shop_id=101 AND shipment_no='SAME' AND revision=2
    """) == [{"n": 2}]
    print("PASS authorized higher revisions restored 2400; old conflict still queryable")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
