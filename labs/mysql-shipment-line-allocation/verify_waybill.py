"""Synthetic carrier contract; only physical-label delivery is authoritative here."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from check import apply, HERE
from verify import execute as sql, interrupt, main, tx


def handle_signed(conn, tenant, provider, account, label):
    """Input is already normalized and verified by an adapter, which this lab does not implement."""
    with tx(conn):
        rows = sql(conn, """SELECT label_role,order_id,parcel_id FROM carrier_label
                            WHERE tenant_id=%s AND provider=%s AND carrier_account=%s AND label=%s""",
                   (tenant, provider, account, label))
        if not rows:
            return "UNMAPPED"
        role, order, parcel = rows[0]
        if role == "GROUP_ONLY":
            return "GROUP_REVIEW"
        scope = (tenant, order, parcel)
        phase = sql(conn, """SELECT phase FROM mall_parcel
                             WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", scope)
        if phase != (("WAYBILL_CREATED",),):
            return "PARCEL_REVIEW"
        if not sql(conn, """SELECT 1 FROM parcel_line
                            WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s LIMIT 1""", scope):
            return "ALLOCATION_UNKNOWN"
        if sql(conn, """SELECT 1 FROM parcel_signed
                        WHERE tenant_id=%s AND order_id=%s AND parcel_id=%s FOR UPDATE""", scope):
            return "REPLAY"
        sql(conn, "INSERT INTO parcel_signed VALUES (%s,%s,%s,%s)", (*scope, label))
        return "SIGNED"


def progress(conn, tenant, order):
    # Joining via the internal parcel once prevents alias labels from multiplying units.
    return sql(conn, """
        SELECT l.line_id,l.units,COALESCE(x.signed_units,0)
        FROM mall_line l LEFT JOIN (
            SELECT a.line_id,SUM(a.qty) AS signed_units
            FROM parcel_line a JOIN parcel_signed s USING (tenant_id,order_id,parcel_id)
            WHERE a.tenant_id=%s AND a.order_id=%s GROUP BY a.line_id
        ) x USING (line_id)
        WHERE l.tenant_id=%s AND l.order_id=%s ORDER BY l.line_id
    """, (tenant, order, tenant, order))


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as obs:
        assert sql(db, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db, "CREATE DATABASE label_fixture")
        for conn in (db, obs):
            sql(conn, "USE label_fixture")
        for name in ("schema.sql", "carrier-label.sql"):
            for ddl in filter(str.strip, (HERE / name).read_text().split(";")):
                sql(db, ddl)
        sql(db, "INSERT INTO mall_order VALUES (1,100),(1,200),(2,100)")
        sql(db, """INSERT INTO mall_line VALUES
                   (1,100,11,500,1000,2,0),(1,100,12,500,800,1,0),
                   (1,200,21,500,700,1,0),(2,100,31,500,500,1,0)""")
        sql(db, """INSERT INTO mall_parcel (tenant_id,order_id,parcel_id) VALUES
                   (1,100,101),(1,100,102),(1,200,201),(2,100,301)""")
        assert apply(db, 1, 100, 101, b"pack-a", [(11, 1)]) == "ALLOCATED"
        assert apply(db, 1, 100, 102, b"pack-b", [(11, 1), (12, 1)]) == "ALLOCATED"
        assert apply(db, 2, 100, 301, b"pack-x", [(31, 1)]) == "ALLOCATED"
        sql(db, "UPDATE mall_parcel SET phase='WAYBILL_CREATED'")
        # M100 is group metadata; C2 and C2-ALT are two trusted labels for the same parcel.
        with db.cursor() as cur:
            cur.executemany("INSERT INTO carrier_label VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", [
                (1,b"fixture",b"shop",b"M100",b"M100","GROUP_ONLY",100,None),
                (1,b"fixture",b"shop",b"C1",b"M100","PHYSICAL",100,101),
                (1,b"fixture",b"shop",b"C2",b"M100","PHYSICAL",100,102),
                (1,b"fixture",b"shop",b"C2-ALT",b"M100","PHYSICAL",100,102),
                (1,b"fixture",b"shop",b"LEGACY",b"M200","PHYSICAL",200,201),
                (2,b"fixture",b"shop",b"C2",b"M100","PHYSICAL",100,301),
            ])
        history = []
        for label, expected, values in (
            (b"C2", "SIGNED", ((11,2,1),(12,1,1))),
            (b"C2", "REPLAY", ((11,2,1),(12,1,1))),
            (b"M100", "GROUP_REVIEW", ((11,2,1),(12,1,1))),
            (b"C1", "SIGNED", ((11,2,2),(12,1,1))),
            (b"C2-ALT", "REPLAY", ((11,2,2),(12,1,1))),
        ):
            assert handle_signed(db, 1, b"fixture", b"shop", label) == expected
            rows = progress(obs, 1, 100)
            assert rows == values
            history.append(sum(row[2] for row in rows))
        assert history == [2,2,2,3,3]
        assert handle_signed(db, 1, b"fixture", b"other", b"C2") == "UNMAPPED"
        assert handle_signed(db, 1, b"fixture", b"shop", b"LEGACY") == "ALLOCATION_UNKNOWN"
        assert progress(obs, 2, 100) == ((31,1,0),)
        assert sql(obs, "SELECT order_id,parcel_id FROM parcel_signed ORDER BY parcel_id") == ((100,101),(100,102))
        print("signed units C2/replay/group/C1/alias = 2/2/2/3/3; original lines = 2+1; "
              "legacy allocation unknown, wrong account unmapped, and other tenant unchanged")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
