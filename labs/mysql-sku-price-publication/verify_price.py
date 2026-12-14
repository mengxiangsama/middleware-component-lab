from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import signal
import sys
import time

import pymysql
from verify import interrupt, main


# A display reader uses only ready, on-shelf rows. LEFT JOIN preserves unpriced SPUs.
READ = """
SELECT p.id, MIN(s.mall_price)
FROM spu AS p LEFT JOIN sku AS s ON s.spu_id=p.id AND s.mall_status=TRUE {gate}
GROUP BY p.id ORDER BY p.id
"""
# Normal writer can publish new or already priced rows at the exact expected revision.
LIVE = """UPDATE sku SET spu_id=%s, mall_price=%s, mall_status=%s,
          price_state='PUBLISHED', price_version=price_version+1
          WHERE id=%s AND price_version=%s"""
# A historical queue can only initialize a still pending row, never change a published offer.
BACKFILL = LIVE + " AND price_state='PENDING'"


def minimum(sql, *flags):
    sql.execute(READ.format(gate=" ".join(flags)))
    return tuple(row[1] for row in sql.fetchall())


def ddl(sql, name):
    for statement in Path(__file__).with_name(name).read_text().split(";"):
        if statement.strip():
            sql.execute(statement)


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as root, root.cursor() as sql:
        sql.execute("SELECT VERSION()")
        assert sql.fetchone()[0] == "8.0.46"
        sql.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert sql.fetchone()[1]
        sql.execute("CREATE DATABASE price_lab")
        sql.execute("USE price_lab")
        ddl(sql, "schema.sql")
        ddl(sql, "migrate.sql")

        sql.execute("SELECT mall_price,mall_status,price_state FROM sku WHERE id=101")
        assert sql.fetchone() == (Decimal("0.00"), 1, "PENDING")
        assert sql.execute(LIVE, (1, "19.99", True, 102, 0)) == 1
        assert sql.execute(LIVE, (1, "3.50", False, 103, 0)) == 1
        assert sql.execute(LIVE, (2, "0.00", True, 201, 0)) == 1
        assert sql.execute(LIVE, (2, "25.99", True, 202, 0)) == 1
        # Deliberately reproduce an older writer linking before the price was ready.
        assert sql.execute("UPDATE sku SET spu_id=1 WHERE id=101") == 1
        zero, paid, paid2 = map(Decimal, ("0.00", "19.99", "25.99"))
        assert minimum(sql) == (zero, zero, zero)
        assert minimum(sql, "AND s.mall_price>0") == (paid, paid2, None)
        gate = "AND s.price_state='PUBLISHED'"
        assert minimum(sql, gate) == (paid, zero, None)
        print("legacy minimum: 0.00 / 0.00 / 0.00; blanket >0 hides intentional zero")
        print("published minimum: 19.99 / 0.00 / NULL; published off-shelf 3.50 excluded")

        cfg = dict(cfg, database="price_lab")

        def late():
            with closing(pymysql.connect(**cfg)) as db, db.cursor() as attempt:
                attempt.execute("SET SESSION innodb_lock_wait_timeout=5")
                return attempt.execute(BACKFILL, (1, "1.50", True, 101, 0))

        # Simulate a stale queued request waiting behind the current publish transaction.
        with closing(pymysql.connect(**cfg)) as writer, writer.cursor() as publish:
            writer.begin()
            assert publish.execute(LIVE, (1, "17.49", True, 101, 0)) == 1
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(late)
                try:
                    deadline = time.monotonic() + 4
                    while True:
                        sql.execute("SELECT COUNT(*) FROM performance_schema.data_lock_waits")
                        if sql.fetchone()[0]:
                            break
                        assert time.monotonic() < deadline, "backfill did not actually wait"
                        time.sleep(.03)
                    assert minimum(sql, gate) == (paid, zero, None)
                    writer.commit()
                except BaseException:
                    writer.rollback()
                    raise
                assert result.result(timeout=5) == 0
        # The old revision and even a wrongly refreshed backfill cannot update the live row.
        assert late() == 0
        assert sql.execute(BACKFILL, (1, "1.50", True, 101, 1)) == 0
        assert minimum(sql, gate) == (Decimal("17.49"), zero, None)
        assert sql.execute(BACKFILL, (3, "29.90", True, 301, 0)) == 1
        assert sql.execute(BACKFILL, (3, "29.90", True, 301, 0)) == 0
        assert minimum(sql, gate) == (Decimal("17.49"), zero, Decimal("29.90"))
        sql.execute("SELECT gift_price FROM sku WHERE id=301")
        assert sql.fetchone()[0] == Decimal("80.00"), "catalog and gift prices differ"
        print("real wait: stale backfill updates 0; live 17.49 retained; replay does not overwrite")
        print("verified backfill changes previously unpriced SPU NULL -> 29.90 once; gift price stays 80.00")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
