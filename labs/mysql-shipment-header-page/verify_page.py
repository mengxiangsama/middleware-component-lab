"""Read-only pagination and count at shipment-header grain, after seeding fixtures."""
import signal
import sys
from contextlib import closing
from pathlib import Path

import pymysql
from verify import interrupt, main

PAGE = Path(__file__).with_name("page.sql").read_text()


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
        def run(sql, params=None):
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else ()

        version, = run("SELECT VERSION()")[0]
        run("CREATE DATABASE shipment_page")
        run("USE shipment_page")
        run("""CREATE TABLE shipment (
                 id INT PRIMARY KEY, created_at DATETIME NOT NULL, fee_cent INT NOT NULL,
                 INDEX timeline (created_at DESC, id DESC)
               ) ENGINE=InnoDB""")
        run("""CREATE TABLE tracking (
                 id INT PRIMARY KEY, shipment_id INT NOT NULL, tracking_no VARCHAR(16) NOT NULL,
                 INDEX shipment_tracking (shipment_id, tracking_no),
                 FOREIGN KEY (shipment_id) REFERENCES shipment(id)
               ) ENGINE=InnoDB""")
        run("""INSERT INTO shipment VALUES
               (101,'2026-12-10 09:00:00',400),
               (102,'2026-12-10 10:00:00',800),
               (103,'2026-12-10 10:00:00',800)""")
        run("INSERT INTO tracking VALUES (4,102,'D'),(3,103,'C'),(1,103,'A'),(2,103,'B')")

        old = ("SELECT h.id, t.tracking_no FROM shipment h "
               "LEFT JOIN tracking t ON t.shipment_id=h.id "
               "ORDER BY h.created_at DESC,h.id DESC,t.id LIMIT 2 OFFSET %s")
        split = [run(old, (i,)) for i in (0, 2)]
        assert split == [((103, "A"), (103, "B")), ((103, "C"), (102, "D"))]
        bad, = run("SELECT SUM(fee_cent),SUM(DISTINCT fee_cent) FROM shipment h "
                   "LEFT JOIN tracking t ON t.shipment_id=h.id")
        assert bad == (3600, 1200)
        print(f"MySQL {version}; wrong joined pages: {split}; fee cents: {bad}")

        def check(offset, tracking, expected, total, fee):
            rows = run(PAGE, {"offset": offset, "size": 2, "tracking": tracking})
            assert rows and all((n, cents) == (total, fee) for _, _, _, n, cents in rows), rows
            groups = {}
            for shipment, child, number, _, _ in rows:
                if shipment is not None:
                    group = groups.setdefault(shipment, [])
                    if child is not None:
                        group.append(number)
                else:
                    assert len(rows) == 1 and child is None and number is None, rows
            assert list(groups.items()) == expected, rows
            print(f"tracking={tracking} offset={offset}: {groups}; total={total}; fee_cent={fee}")

        check(0, None, [(103, ["A", "B", "C"]), (102, ["D"])], 3, 2000)
        check(2, None, [(101, [])], 3, 2000)
        check(4, None, [], 3, 2000)
        check(0, "B", [(103, ["A", "B", "C"])], 1, 800)
        check(0, "missing", [], 0, 0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
