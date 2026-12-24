"""MySQL 8.0.46 numeric multi-valued index for public catalog coupon candidates."""
from contextlib import closing
import json
from pathlib import Path
import signal
import sys

import pymysql
from verify import main, interrupt

HERE = Path(__file__).resolve().parent
NEIGHBOR = 9007199254740992
TARGET = NEIGHBOR + 1
# Call with a positive, exact integer (Java Long/BigInteger, not double).
LIMITED = """SELECT coupon_id FROM coupon_scope_catalog
WHERE scope_kind='LIMITED' AND CAST(%s AS UNSIGNED) MEMBER OF(spu_ids)"""
CANDIDATES = LIMITED + """
UNION ALL
SELECT coupon_id FROM coupon_scope_catalog WHERE scope_kind='ALL'
ORDER BY coupon_id
"""


def same(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as c:
        c.execute("CREATE DATABASE lab")
        c.execute("USE lab")
        c.execute((HERE / "json-scope-index.sql").read_text())
        c.executemany("INSERT INTO coupon_scope_catalog VALUES (%s,%s,%s)", [
            (1, "ALL", None),
            (2, "LIMITED", "[]"),
            (3, "LIMITED", json.dumps([NEIGHBOR])),
            (4, "LIMITED", json.dumps([TARGET, 42])),
            (5, "LIMITED", json.dumps([TARGET])),
        ])
        c.executemany("INSERT INTO coupon_scope_catalog VALUES (%s,'LIMITED',%s)",
                      [(i, json.dumps([i])) for i in range(1000, 5096)])
        c.execute("ANALYZE TABLE coupon_scope_catalog")
        c.fetchall()

        for kind, raw in (
            ("LIMITED", None), ("LIMITED", json.dumps([str(TARGET)])),
            ("LIMITED", '{"typo":42}'), ("LIMITED", "null"),
            ("LIMITED", "[0]"), ("ALL", "[]"),
        ):
            try:
                c.execute("INSERT INTO coupon_scope_catalog VALUES (99,%s,%s)", (kind, raw))
            except pymysql.MySQLError as error:
                if error.args[0] not in (1235, 3819, 3903, 3904):
                    raise
                print(f"rejected {kind} {raw}: MySQL {error.args[0]}")
            else:
                raise AssertionError(f"bad scope accepted: {kind}, {raw}")
        c.execute("SELECT coupon_id FROM coupon_scope_catalog WHERE coupon_id=99")
        same(c.fetchall(), ())

        for spu, ids in ((TARGET, (1, 4, 5)), (NEIGHBOR, (1, 3)), (42, (1, 4)), (999, (1,))):
            c.execute(CANDIDATES, (spu,))
            same(tuple(row[0] for row in c.fetchall()), ids)
            print(f"SPU {spu}: coupon candidates {ids}")

        c.execute("SELECT %s MEMBER OF(spu_ids), CAST(%s AS UNSIGNED) MEMBER OF(spu_ids) "
                  "FROM coupon_scope_catalog WHERE coupon_id=5", (str(TARGET), TARGET))
        same(c.fetchone(), (0, 1))
        c.execute("EXPLAIN FORMAT=JSON " + LIMITED, (TARGET,))
        table = json.loads(c.fetchone()[0])["query_block"]["table"]
        same(table["key"], "by_spu")
        print("text membership=0, numeric membership=1; optimizer key=by_spu")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg) for arg in sys.argv[1:]), exercise=exercise)
