"""Synthetic unit-of-money and source attribution cases on real MySQL."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql
from verify import execute, interrupt, main

QUERY = Path(__file__).with_name("report.sql").read_text()
PARAMS = {"start": "2026-12-22 00:00:00", "end": "2026-12-23 00:00:00", "channel": "APP"}


def exercise(config, data):
    with closing(pymysql.connect(**config)) as db:
        version, directory = execute(db, "SELECT VERSION(), @@datadir")[0]
        if version != "8.0.46" or Path(directory) != data:
            raise RuntimeError("not pinned isolated MySQL")
        execute(db, "CREATE DATABASE attribution_lab")
        execute(db, "USE attribution_lab")
        execute(db, """CREATE TABLE member_dimension (
            member_id INT PRIMARY KEY, acquisition_channel VARCHAR(20) NULL
        ) ENGINE=InnoDB""")
        execute(db, """CREATE TABLE payment (
            payment_id INT PRIMARY KEY, member_id INT NOT NULL,
            category VARCHAR(20) NOT NULL, successful TINYINT NOT NULL,
            paid_at DATETIME NOT NULL, cents INT UNSIGNED NOT NULL,
            INDEX (category,successful,member_id,paid_at)
        ) ENGINE=InnoDB""")
        execute(db, """INSERT INTO member_dimension VALUES (101,'APP'),(102,'APP'),(104,'WEB')""")
        execute(db, """INSERT INTO payment VALUES
            (1,101,'DRAW',1,'2026-12-22 00:00:00',700),
            (2,101,'DRAW',1,'2026-12-22 16:00:00',300),
            (3,102,'DRAW',1,'2026-12-22 19:00:00',500),
            (4,103,'DRAW',1,'2026-12-22 19:00:00',700),
            (5,104,'DRAW',1,'2026-12-22 20:00:00',400),
            (6,102,'DRAW',1,'2026-12-21 16:00:00',200),
            (7,103,'DRAW',1,'2026-12-21 11:00:00',100),
            (8,101,'MALL',1,'2026-12-21 11:00:00',800),
            (9,101,'DRAW',0,'2026-12-21 11:00:00',999),
            (10,101,'DRAW',1,'2026-12-23 00:00:00',999)""")
        db.commit()

        def check(expected):
            (actual,) = execute(db, QUERY, PARAMS)
            assert actual == expected, actual
            assert actual[0] == sum(actual[1:4]), actual

        check((2600, 1500, 700, 400, 1000))
        naive, = execute(db, """SELECT GROUP_CONCAT(p.payment_id ORDER BY p.payment_id)
            FROM payment p
            LEFT JOIN member_dimension m
              ON p.member_id=m.member_id AND m.acquisition_channel='APP'
            WHERE p.payment_id BETWEEN 1 AND 5 AND m.member_id IS NULL""")
        assert naive == ("4,5",), naive
        assert execute(db, "SELECT cents FROM payment WHERE payment_id=1") == ((700,),)
        print(f"MySQL {version}: paid=2600; APP=1500; pending=700; excluded=400; first day=1000 not 700")
        print("prefiltered dimension mislabels known excluded payment 5 as unmatched")

        db.begin()
        execute(db, "INSERT INTO member_dimension VALUES (103,NULL)")
        check((2600, 1500, 700, 400, 1000))
        execute(db, "UPDATE member_dimension SET acquisition_channel='APP' WHERE member_id=103")
        check((2600, 2200, 0, 400, 1000))
        db.rollback()
        check((2600, 1500, 700, 400, 1000))
        execute(db, "INSERT INTO member_dimension VALUES (103,'APP')")
        db.commit()
        check((2600, 2200, 0, 400, 1000))
        print("unknown channel stays pending; rollback restores pending; confirmed APP repeat shifts 700 only")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:4]), exercise=exercise)
