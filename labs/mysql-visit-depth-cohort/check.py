"""A home visit belongs to its entry's business day, not each scroll sample's day."""
import signal
import sys
from pathlib import Path

import pymysql
from verify import execute, interrupt, main

SQL = Path(__file__).with_name("report.sql").read_text(encoding="utf-8")
START, END = "2026-12-22 16:00:00", "2026-12-23 16:00:00"


def exercise(config, _data):
    with pymysql.connect(**dict(config, autocommit=True)) as conn:
        execute(conn,"CREATE DATABASE visit_depth")
        execute(conn,"USE visit_depth")
        execute(conn,"""CREATE TABLE home_entry (
          tenant VARCHAR(8) NOT NULL, visit_id INT NOT NULL, member_id INT NULL,
          entered_utc DATETIME(6) NOT NULL, PRIMARY KEY (tenant, visit_id),
          KEY (tenant, entered_utc, visit_id)) ENGINE=InnoDB""")
        execute(conn,"""CREATE TABLE home_screen (
          tenant VARCHAR(8) NOT NULL, sample_id INT NOT NULL, visit_id INT NOT NULL,
          sampled_utc DATETIME(6) NOT NULL, screen_no INT NOT NULL CHECK (screen_no > 0),
          PRIMARY KEY (tenant, sample_id), KEY (tenant, visit_id, sampled_utc)) ENGINE=InnoDB""")
        execute(conn,"""INSERT INTO home_entry VALUES
          ('east',1,7,'2026-12-23 15:58:00'),('east',2,7,'2026-12-23 10:00:00'),
          ('east',3,8,'2026-12-23 12:00:00'),('east',4,NULL,'2026-12-23 12:00:00'),
          ('east',5,9,'2026-12-23 13:00:00'),('east',6,10,%s),
          ('east',7,20,'2026-12-22 15:55:00'),('east',8,11,'2026-12-23 14:00:00'),
          ('west',5,9,'2026-12-23 13:00:00')""",(END,))
        execute(conn,"""INSERT INTO home_screen VALUES
          ('east',1,1,'2026-12-23 15:59:00',6),('east',2,1,'2026-12-23 16:00:01',7),
          ('east',3,1,'2026-12-23 16:00:02',7),('east',4,2,'2026-12-23 10:00:10',7),
          ('east',5,3,'2026-12-23 12:01:00',5),('east',6,3,'2026-12-23 12:30:00',7),
          ('east',7,4,'2026-12-23 12:02:00',7),('east',8,6,'2026-12-23 16:00:01',7),
          ('east',9,7,%s,7),('east',10,8,'2026-12-23 13:59:59.999999',7),
          ('east',11,99,'2026-12-23 12:00:00',7),('west',1,5,'2026-12-23 13:01:00',7)""",(START,))

        params = ("east",START,END)
        assert execute(conn, SQL, params) == ((6,4,1,3,3,1,1,1),)
        clipped = SQL.replace("GROUP BY e.tenant","AND s.sampled_utc < %s\n  GROUP BY e.tenant")
        assert execute(conn, clipped, (*params,END)) == ((6,4,1,3,2,1,1,1),)
        unbounded = SQL.replace("AND s.sampled_utc >= e.entered_utc","").replace(
            "AND s.sampled_utc < e.entered_utc + INTERVAL 30 MINUTE","")
        assert execute(conn, unbounded, params) == ((6,4,1,5,5,1,3,1),)
        assert execute(conn, SQL, ("west",START,END)) == ((1,1,0,1,1,0,1,0),)
        assert execute(conn, SQL, ("east",END,"2026-12-24 16:00:00")) == ((1,1,0,1,1,0,1,0),)
        assert execute(conn, SQL, ("none",START,END)) == ((0,0,0,0,0,0,0,0),)
        print("MySQL",execute(conn,"SELECT VERSION()")[0][0])
        print("entry cohort: 6 visits, 4 login UV, 1 guest; screen 6 recorded in 1 visit; "
              "reached >=6: 3 visits/1 login UV/1 guest; reached >=7: 3 vs clipped 2; "
              "unbounded join incorrectly reports 5; next day 1")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions are required")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
