"""Synthetic booked/current valuation with one authoritative quantity per line."""
import signal
import sys
from contextlib import closing
from pathlib import Path

import pymysql
from verify import interrupt, main

PAGE = Path(__file__).with_name("value-page.sql").read_text()


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        def run(sql, params=None):
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else ()

        version, = run("SELECT VERSION()")[0]
        print(f"MySQL {version}; shipment valuation")
        run("CREATE DATABASE shipment_value")
        run("USE shipment_value")
        run("""CREATE TABLE shipment (
                 id INT PRIMARY KEY, created_at DATETIME NOT NULL
               ) ENGINE=InnoDB""")
        run("""CREATE TABLE catalog_price (
                 sku INT PRIMARY KEY, unit_cent INT UNSIGNED NOT NULL
               ) ENGINE=InnoDB""")
        run("""CREATE TABLE shipment_item (
                 shipment_id INT NOT NULL, line_id INT NOT NULL, sku INT NOT NULL,
                 units INT UNSIGNED NOT NULL CHECK (units > 0), booked_cent INT UNSIGNED,
                 PRIMARY KEY (shipment_id, line_id),
                 FOREIGN KEY (shipment_id) REFERENCES shipment(id)
               ) ENGINE=InnoDB""")
        cur.executemany("INSERT INTO shipment VALUES (%s,'2026-12-10 10:00:00')",
                        [(i,) for i in range(100, 107)])
        run("INSERT INTO catalog_price VALUES (1,2000),(2,0),(3,1500),(4,2500),(5,5001)")
        run("""INSERT INTO shipment_item VALUES
               (104,1,1,3,1250),(104,2,2,1,0),(104,3,6,2,NULL),
               (103,1,1,3,1250),(103,2,2,1,0),
               (102,1,3,2,1500),(101,1,4,2,2500),(100,1,5,1,5001),
               (105,1,2,1,0)""")  # 106 is a header without eligible lines.

        old = run("""SELECT l.shipment_id,SUM(c.unit_cent) FROM shipment_item l
                     LEFT JOIN catalog_price c ON c.sku=l.sku
                     WHERE l.shipment_id IN (103,104)
                     GROUP BY l.shipment_id ORDER BY l.shipment_id""")
        assert old == ((103, 2000), (104, 2000)), old
        top = run("""SELECT id FROM shipment
                     WHERE EXISTS (SELECT 1 FROM shipment_item l WHERE l.shipment_id=shipment.id)
                     ORDER BY created_at DESC,id DESC LIMIT 2""")
        assert top == ((105,), (104,)), top  # Post-filtering would return no first-page rows.
        print(f"Wrong unit-once totals={old}; raw first page then range filter: empty from {top}")

        def check(mode, view, offset, expected, *, lo=3000, hi=5000, size=2):
            assert mode in {"booked", "current"} and view in {"range", "pending"}
            assert 0 <= lo <= hi and 1 <= size <= 100 and offset >= 0
            raw = run(PAGE, {"mode": mode, "view": view, "min": lo, "max": hi,
                             "offset": offset, "size": size})
            assert raw == expected, raw
            print(f"{mode}/{view} {lo}..{hi} offset={offset}: {raw}")

        check("booked", "range", 0, ((103, 4, 0, 3750, 3), (102, 2, 0, 3000, 3)))
        check("booked", "range", 2, ((101, 2, 0, 5000, 3),))
        check("booked", "range", 4, ((None, None, None, None, 3),))
        check("current", "range", 0, ((102, 2, 0, 3000, 2), (101, 2, 0, 5000, 2)))
        check("current", "range", 0, ((103, 4, 0, 6000, 1),), lo=6000, hi=6000)
        check("booked", "range", 0, ((105, 1, 0, 0, 1),), lo=0, hi=0)
        for mode in ("booked", "current"):
            check(mode, "pending", 0, ((104, 6, 2, None, 1),))

        # Repair the live catalog only; never use it to overwrite unknown booked values.
        run("UPDATE catalog_price SET unit_cent=1666 WHERE sku=1")
        run("INSERT INTO catalog_price VALUES (6,0)")
        check("current", "range", 0, ((104, 6, 0, 4998, 4), (103, 4, 0, 4998, 4)))
        check("current", "pending", 0, ((None, None, None, None, 0),))
        check("booked", "range", 0, ((103, 4, 0, 3750, 3), (102, 2, 0, 3000, 3)))
        check("booked", "pending", 0, ((104, 6, 2, None, 1),))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
