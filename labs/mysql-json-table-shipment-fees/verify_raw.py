from contextlib import closing
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import signal
import sys

import pymysql
from raw_fees import accept

HERE = Path(__file__).resolve().parent


def check(got, expected):
    if got != expected:
        raise AssertionError((got, expected))


def rejected(call, kind, message):
    try:
        call()
    except kind as error:
        if message not in str(error):
            raise
    else:
        raise AssertionError(f"missing rejection: {message}")


def query(db, sql, args=None):
    with db.cursor() as cur:
        cur.execute(sql,args)
        return cur.fetchall() if cur.description else ()


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as observer:
        check(query(db,"SELECT VERSION(),@@default_storage_engine"),(("8.0.46","InnoDB"),))
        for conn in (db, observer):
            query(conn,"CREATE DATABASE IF NOT EXISTS raw_fee_lab")
            conn.select_db("raw_fee_lab")
        query(db,"CREATE TABLE fee_batch(batch_id INT PRIMARY KEY,payload JSON NOT NULL) ENGINE=InnoDB")
        query(db,(HERE/"raw-receipt.sql").read_text())
        repeat = br'{"currency":"CNY","fees":[{"amount":12.30,"am\u006funt":19.30}]}'
        precision = b'{"currency":"CNY","fees":[{"amount":12.30000000000000001}]}'
        good = b'{"currency":"CNY","fees":[{"amount":12.30},{"amount":-0.25}]}'
        query(db,"INSERT INTO fee_batch VALUES (1,%s),(2,%s)",(repeat,precision))
        previous = query(db,(HERE/"exact-fees.sql").read_text())
        check(previous,((1,"READY",1,0,Decimal("19.30")),
                        (2,"READY",1,0,Decimal("12.30"))))
        print("Existing check on normalized JSON: duplicate member becomes 19.30; excess precision becomes 12.30")
        for raw, reason in [(repeat,"duplicate JSON member"),(precision,"cent-exact"),
                            (good.replace(b"12.30",b"1230e-2"),"cent-exact"),
                            (good.replace(b"12.30",b'"12.30"'),"cent-exact"),
                            (good.replace(b"12.30",b"null"),"cent-exact"),
                            (good.replace(b"CNY",b"USD"),"expected CNY")]:
            rejected(lambda: accept(db,1,raw),ValueError,reason)
        check(query(observer,"SELECT COUNT(*) FROM raw_fee_receipt"),((0,),))

        def fail():
            check(query(observer,"SELECT COUNT(*) FROM raw_fee_receipt"),((0,),))
            raise RuntimeError("before commit")

        rejected(lambda: accept(db,1,good,before_commit=fail),RuntimeError,"before commit")
        check(query(observer,"SELECT COUNT(*) FROM raw_fee_receipt"),((0,),))
        check(accept(db,1,good),("accepted",1205))
        check(accept(db,1,good),("replay",1205))
        rejected(lambda: accept(db,1,good.replace(b"12.30",b"12.31")),ValueError,"different bytes")
        check(query(observer,"SELECT original,total_cents FROM raw_fee_receipt"),((good,1205),))
        check(query(observer,"""
            SELECT j.pos,j.amount_cents FROM raw_fee_receipt AS r,
            JSON_TABLE(r.normalized,'$[*]' COLUMNS (
                pos FOR ORDINALITY, amount_cents BIGINT PATH '$' ERROR ON ERROR)) AS j
            ORDER BY j.pos
        """),((1,1230),(2,-25)))
        print("Original bytes: invalid inputs/rollback write 0; corrected batch gives 1230 - 25 = 1205 cents once")


if __name__ == "__main__":
    path = HERE.parent / "mysql-commission-settlement" / "verify.py"
    spec = spec_from_file_location("mysql_fixture", path)
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    signal.signal(signal.SIGTERM, fixture.interrupt)
    fixture.main(*(Path(a).resolve() for a in sys.argv[1:]), exercise=exercise)
