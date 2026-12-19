from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute, interrupt, main


P = "home"
D1 = "2026-12-18 16:00:00"  # 12-19 00:00 China
D2 = "2026-12-19 16:00:00"
D3 = "2026-12-20 16:00:00"
REPORT = Path(__file__).with_name("report.sql").read_text()


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def exercise(config, _):
    with closing(pymysql.connect(**config)) as c:
        execute(c, "CREATE DATABASE tenant_uv")
        c.select_db("tenant_uv")
        execute(c, """CREATE TABLE visit_event(
             event_id INT PRIMARY KEY, happened_utc DATETIME NOT NULL, page_code VARCHAR(12) NOT NULL,
             signed_in BOOLEAN NOT NULL CHECK(signed_in IN (0,1)),
             shop_id INT UNSIGNED NULL, member_id BIGINT UNSIGNED NULL,
             KEY page_time(page_code,happened_utc)
        ) ENGINE=InnoDB""")
        execute(c, """INSERT INTO visit_event VALUES
            (1,%s,'home',1,1,23),(2,'2026-12-19 02:01:00','home',1,12,3),
            (3,'2026-12-19 02:02:00','home',1,1,NULL),(4,'2026-12-19 02:03:00','home',0,1,NULL),
            (5,%s,'home',1,1,23),(6,'2026-12-20 02:01:00','home',1,2,23),
            (7,'2026-12-20 02:02:00','home',1,NULL,99),(8,'2026-12-20 02:03:00','home',0,2,NULL),
            (9,'2026-12-20 02:04:00','cart',1,7,777),(10,%s,'home',1,8,888)
        """, (D1, D2, D3))
        check(execute(c, REPORT, (P, D1, D2)), ((4, 1, 3, 1, 2),))
        check(execute(c, REPORT, (P, D2, D3)), ((4, 1, 3, 1, 2),))
        check(execute(c, REPORT, (P, D1, D3)), ((8, 2, 6, 2, 3),))
        check(execute(c, """SELECT COUNT(DISTINCT member_id),
                                   COUNT(DISTINCT CONCAT(shop_id,member_id))
                            FROM visit_event WHERE page_code=%s
                              AND happened_utc >= %s AND happened_utc < %s
                              AND signed_in=1 AND shop_id IS NOT NULL AND member_id IS NOT NULL
                         """, (P, D1, D3)), ((2, 2),))
        check(execute(c, """SELECT shop_id, member_id FROM visit_event WHERE page_code=%s
                              AND happened_utc >= %s AND happened_utc < %s
                              AND signed_in=1 AND shop_id IS NOT NULL AND member_id IS NOT NULL
                            GROUP BY shop_id,member_id ORDER BY shop_id,member_id
                         """, (P, D1, D3)), ((1, 23), (2, 23), (12, 3)))
        print("PV 8 = guest 2 + login 6; login identity unknown for 2 visits; known exact UV 3 (daily 2+2; bare or concatenated ID 2)")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
