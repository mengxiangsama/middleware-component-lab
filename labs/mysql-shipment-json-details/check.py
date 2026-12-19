import json
import signal
import sys
from pathlib import Path

import pymysql
from verify import execute, interrupt, main

SQL = Path(__file__).with_name("page.sql").read_text(encoding="utf-8")


def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")


def read_page(conn, sql=SQL, tenant="east", after=0, size=2):
    return [(i, json.loads(lines)) for i, lines in execute(conn, sql, (tenant, after, size))]


def exercise(config, _data):
    with pymysql.connect(**dict(config, autocommit=True)) as conn:
        execute(conn, "CREATE DATABASE shipment_json")
        execute(conn, "USE shipment_json")
        execute(conn, """CREATE TABLE shipment_header (
                      tenant VARCHAR(8), shipment_id INT,
                      PRIMARY KEY (tenant,shipment_id)) ENGINE=InnoDB""")
        execute(conn, """CREATE TABLE shipment_line (
                      tenant VARCHAR(8), shipment_id INT, line_no INT,
                      sku VARCHAR(12) NOT NULL, waybill VARCHAR(24) NOT NULL,
                      cents INT UNSIGNED NOT NULL, state VARCHAR(8) NOT NULL,
                      PRIMARY KEY (tenant,shipment_id,line_no),
                      FOREIGN KEY (tenant,shipment_id)
                          REFERENCES shipment_header(tenant,shipment_id)) ENGINE=InnoDB""")
        execute(conn, """INSERT INTO shipment_header VALUES
                      ('east',103),('east',102),('east',101),('west',101)""")
        execute(conn, """INSERT INTO shipment_line VALUES
                      ('east',101,30,'SKU-Y','1234567890123456789',500,'ACTIVE'),
                      ('east',101,20,'SKU-X','000042',250,'ACTIVE'),
                      ('east',102,10,'SKU-X','VOID',777,'VOID'),
                      ('west',101,10,'SKU-W','WEST',888,'ACTIVE'),
                      ('east',101,10,'SKU-X','000042',250,'ACTIVE'),
                      ('east',103,10,'SKU-X','000043',300,'ACTIVE')""")
        lines = [
            {"line": 10, "sku": "SKU-X", "waybill": "000042", "cents": 250},
            {"line": 20, "sku": "SKU-X", "waybill": "000042", "cents": 250},
            {"line": 30, "sku": "SKU-Y", "waybill": "1234567890123456789", "cents": 500},
        ]
        first = read_page(conn)
        equal(first, [(101, lines), (102, [])])
        equal(sum(line["cents"] for line in first[0][1]), 1000)
        equal(read_page(conn, after=102), [
            (103, [{"line": 10, "sku": "SKU-X", "waybill": "000043", "cents": 300}])
        ])
        equal(read_page(conn, tenant="west")[0][1][0]["waybill"], "WEST")
        default = SQL.replace("ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING", "")
        equal(read_page(conn, sql=default), [(101, lines[:1]), (102, [])])
        bad_empty = execute(conn, """SELECT JSON_ARRAYAGG(d.line_no)
            FROM shipment_header AS h LEFT JOIN shipment_line AS d
              ON d.tenant=h.tenant AND d.shipment_id=h.shipment_id AND d.state='ACTIVE'
            WHERE h.tenant='east' AND h.shipment_id=102""")
        equal(json.loads(bad_empty[0][0]), [None])
        print("full frame: 101=[10,20,30] / 1000 cents; 102=[]; next page 103; "
              "default frame on first row=[10]; LEFT JOIN aggregation=[null]")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
