"""Compare current-state queries on one isolated ClickHouse catalog."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import chdb
from chdb.session import Session


def query(db, sql):
    return str(db.query(sql, "TSV")).strip()


def expect(db, sql, wanted):
    got = query(db, sql)
    if got != wanted:
        raise AssertionError(f"wanted {wanted!r}, got {got!r}\n{sql}")


def verify(db):
    print(f"chDB {chdb.__version__}, ClickHouse {query(db, 'SELECT version()')}")
    db.query("""
        CREATE TABLE catalog (
            shop UInt16, sku String, rev UInt64, cents UInt32, listed UInt8
        ) ENGINE = ReplacingMergeTree(rev) ORDER BY (shop, sku)
    """)
    db.query("SYSTEM STOP MERGES catalog")
    for event in (
        "1,'A',1,19900,1", "1,'A',3,0,0", "1,'A',2,18900,1",
        "1,'B',1,31000,1", "2,'A',1,20500,1",
    ):
        db.query(f"INSERT INTO catalog VALUES ({event})")
    expect(db, "SELECT count() FROM catalog", "5")
    final_good = """
        SELECT shop,sku,rev,cents FROM catalog FINAL WHERE listed=1
        ORDER BY shop,sku SETTINGS optimize_move_to_prewhere=0
    """
    final_bad = final_good.replace("WHERE listed=1", "PREWHERE listed=1")
    argmax_good = """
        SELECT shop,sku,latest.1,latest.2 FROM (
            SELECT shop,sku,argMax(tuple(rev,cents,listed),rev) AS latest
            FROM catalog GROUP BY shop,sku
        ) WHERE latest.3=1 ORDER BY shop,sku
    """
    live_only = "1\tB\t1\t31000\n2\tA\t1\t20500"
    resurrected = "1\tA\t2\t18900\n" + live_only
    expect(db, final_good, live_only)
    expect(db, final_bad, resurrected)
    expect(db, argmax_good, live_only)
    print("before relisting: correct shop 1 shows only B; mutating PREWHERE resurrects A/v2 at 18900")
    db.query("INSERT INTO catalog VALUES (1,'A',4,21900,1)")
    relisted = "1\tA\t4\t21900\n" + live_only
    expect(db, final_good, relisted)
    expect(db, argmax_good, relisted)
    print("explicit relisting v4 returns A at 21900; other shop's same SKU retained independently")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="clickhouse-catalog-state-") as tmp:
        with closing(Session(str(Path(tmp) / "engine"))) as engine:
            verify(engine)
