from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import chdb
from chdb.session import Session


def result(db, sql):
    return [json.loads(row) for row in str(db.query(sql, "JSONCompactEachRow")).splitlines()]


with TemporaryDirectory(prefix="shipment-array-clickhouse-") as tmp:
    with closing(Session(str(Path(tmp) / "engine"))) as db:
        version = result(db, "SELECT version()")[0][0]
        db.query("CREATE TABLE shipment (tracking String, codes Array(String)) ENGINE=Memory")
        db.query("""INSERT INTO shipment VALUES ('000021',['PACKED','RETRY','RETRY']),
                    ('000022',[]),('000023',['PACKED'])""")
        naive = """SELECT count(), countIf(code='RETRY'), uniqExact(tracking)
                   FROM shipment ARRAY JOIN codes AS code"""
        keep_empty = """SELECT count(), countIf(code='RETRY'), uniqExact(tracking),
                               uniqExactIf(tracking,code='RETRY')
                        FROM shipment LEFT ARRAY JOIN codes AS code"""
        assert result(db, naive) == [[4, 2, 2]]
        assert result(db, keep_empty) == [[5, 2, 3, 1]]
        assert result(db, """SELECT tracking,code FROM shipment LEFT ARRAY JOIN codes AS code
                             WHERE empty(codes)""") == [["000022", ""]]
        sql = Path(__file__).with_name("query.sql").read_text()
        assert result(db, sql) == [[3, 1, 1]]
        print(f"chDB {chdb.__version__} / ClickHouse {version}")
        print("ordinary ARRAY JOIN: 4 event rows, 2 RETRY events, only 2 shipment IDs")
        print("LEFT ARRAY JOIN: 5 rows including a placeholder; 3 orders, 1 with retry")
        print("shipment grain: 3 total, 1 with retry, 1 without event")
