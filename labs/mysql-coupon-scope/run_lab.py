"""Run against a fresh, isolated MySQL instance, not any configured database."""
import signal
import sys
from contextlib import closing
from pathlib import Path

import pymysql
from verify import interrupt, main

HERE = Path(__file__).resolve().parent


def run(config, _data):
    with closing(pymysql.connect(**config)) as admin:
        with admin.cursor() as cur:
            cur.execute("SELECT VERSION(), @@default_storage_engine")
            version, engine = cur.fetchone()
            assert version.startswith("8.0.46") and engine == "InnoDB", (version, engine)
            cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            cipher = cur.fetchone()[1]
            assert cipher
            print("server", version, engine, cipher)
            cur.execute("CREATE DATABASE coupon_scope_lab")
    config = dict(config, database="coupon_scope_lab")
    statement = (HERE / "quote.sql").read_text()
    with closing(pymysql.connect(**config)) as writer, writer.cursor() as w, \
         closing(pymysql.connect(**config)) as reader, reader.cursor() as r:
        for ddl in (HERE / "schema.sql").read_text().split(";"):
            if ddl.strip():
                w.execute(ddl)
        w.executemany("INSERT INTO coupon_policy VALUES (%s,%s,%s,%s)", [
            (101, "SPU", 10000, 1500), (102, "ALL", 10000, 1000),
            (103, "SPU", 0, 5000), (104, "SPU", 10000, 1500),
            (105, "SPU", 0, 1200), (106, "SPU", 0, 6000), (107, "ALL", 1, 8000),
        ])
        w.executemany("INSERT INTO buyer_coupon VALUES (%s,%s)",
                      [(7, key) for key in range(101, 107)] + [(8, 107)])
        w.executemany("INSERT INTO coupon_spu VALUES (%s,%s)", [
            (101, 11), (101, 12), (104, 11), (104, 12), (105, 11), (106, 77),
        ])
        w.executemany("INSERT INTO checkout_line VALUES (%s,%s,%s,%s,%s,%s,%s)", [
            (7, 10, 1, 11, 1000, 1, 1), (7, 10, 2, 99, 9000, 1, 1),
            (7, 10, 3, 12, 90000, 1, 0), (8, 10, 1, 11, 90000, 1, 1),
            (7, 10, 4, 77, 0, 1, 1),
            (7, 20, 1, 11, 2500, 2, 1), (7, 20, 2, 11, 5000, 1, 1),
            (7, 20, 3, 12, 95000, 1, 0), (7, 21, 1, 11, 4999, 2, 1),
        ])

        def quote(cart, sql=statement):
            r.execute(sql, (7, cart, 7))
            return tuple((k, int(subtotal), int(discount)) for k, subtotal, discount in r.fetchall())

        r.execute("SELECT SUM(unit_price_cent * quantity) FROM checkout_line "
                  "WHERE buyer_id=7 AND cart_id=10 AND selected=1")
        assert r.fetchone()[0] == 10000
        mixed = quote(10)
        assert mixed == ((102, 10000, 1000), (105, 1000, 1000)), mixed
        # Negative control: accidentally count the whole cart for every coupon.
        wrong = statement[:statement.index("    WHERE c.scope_mode")] + statement[statement.index("    GROUP BY c.coupon_id"):]
        assert any(k == 101 for k, _, _ in quote(10, wrong))
        exact = quote(20)
        assert exact == ((101, 10000, 1500), (104, 10000, 1500),
                         (105, 10000, 1200), (102, 10000, 1000)), exact
        # Negative control: equal amounts on separate line IDs must both count.
        assert all(k not in (101, 104) for k, _, _ in quote(20, statement.replace(
            "SUM(b.line_cent)", "SUM(DISTINCT b.line_cent)")))
        assert quote(21) == ((105, 9998, 1200),)
        assert quote(404) == ()
        w.execute("UPDATE checkout_line SET unit_price_cent=4999 "
                  "WHERE buyer_id=7 AND cart_id=20 AND line_id=2")
        requote = quote(20)
        assert requote == ((105, 9999, 1200),), requote
        print("mixed", mixed, "exact", exact, "reprice", requote)
        print("PASS: range, ownership, selection, zero/empty scope, caps, ties, two negative controls")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(value).resolve() for value in sys.argv[1:]), exercise=run)
