import json
from pathlib import Path
from tempfile import TemporaryDirectory
from chdb.session import Session

def rows(session, sql):
    return [json.loads(line) for line in str(session.query(sql, "JSONEachRow")).splitlines()]

with TemporaryDirectory(prefix="clickhouse-price-window-data-") as directory:
    db = Session(directory)
    try:
        db.query("""
        CREATE TABLE offers (
            sku String, at DateTime64(3, 'Asia/Shanghai'),
            source_seq UInt64, price Decimal(12, 4)
        ) ENGINE = MergeTree ORDER BY (sku, at, source_seq)
        """)
        db.query("""
        INSERT INTO offers VALUES
          ('000042','2026-12-07 08:12:00.000',1,12.1000),
          ('000042','2026-12-07 08:59:55.000',2,12.3401),
          ('000042','2026-12-07 09:00:00.000',5,12.3549),
          ('000042','2026-12-07 09:00:00.000',4,12.3499),
          ('000042','2026-12-07 09:10:00.000',6,12.3500),
          ('000042','2026-12-07 09:30:00.000',7,12.3500),
          ('000042','2026-12-07 10:00:00.000',8,14.0000),
          ('000043','2026-12-07 09:05:00.000',1,5.5000)
        """)
        bad = rows(db, """
            SELECT sku, source_seq,
                   toDecimalString(lagInFrame(toNullable(price), 1) OVER (
                       PARTITION BY sku ORDER BY at, source_seq
                       ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
                   ), 4) AS previous_text
            FROM offers
            WHERE at >= '2026-12-07 09:00:00' AND at < '2026-12-07 10:00:00'
            ORDER BY sku, at, source_seq
        """)
        assert bad[0] == {"sku": "000042", "source_seq": 4, "previous_text": None}, bad
        actual = rows(db, Path(__file__).with_name("query.sql").read_text())
        expected = [
            ("000042", 4, "12.3499", "12.3401", "0.0098"),
            ("000042", 5, "12.3549", "12.3499", "0.0050"),
            ("000042", 6, "12.3500", "12.3549", "-0.0049"),
            ("000042", 7, "12.3500", "12.3500", "0.0000"),
            ("000043", 1, "5.5000", None, None),
        ]
        actual_tuples = [tuple(r[k] for k in (
            "sku", "source_seq", "price_text", "previous_text", "change_text"
        )) for r in actual]
        assert actual_tuples == expected, actual_tuples
        print("ClickHouse engine:", str(db.query("SELECT version()", "CSV")).strip())
        print("PASS direct filtering drops the predecessor; retained precursor:", actual_tuples)
    finally:
        db.close()
