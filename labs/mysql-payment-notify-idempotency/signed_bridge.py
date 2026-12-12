"""End-to-end fixture through Java verification and the existing MySQL capture path."""
from contextlib import closing
from functools import partial
from pathlib import Path
import signal
import subprocess
import sys

import pymysql

from verify import Capture, HERE, connect, fixture, process, sql


def exercise(config, _data, jars):
    with closing(pymysql.connect(**config)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE signed_lab")
    cfg = dict(config, database="signed_lab")
    with closing(connect(cfg)) as write, closing(connect(cfg)) as observer:
        for statement in filter(str.strip, (HERE / "schema.sql").read_text().split(";")):
            sql(write, statement)
        sql(write, """INSERT INTO sale_order (id,channel,merchant,currency,expected_minor) VALUES
              (801,'alipay','2088000000000001','CNY',1990),
              (802,'alipay','2088000000000002','CNY',1990)""")

        def counts():
            return tuple(sql(observer, f"SELECT COUNT(*) FROM {table}")[0][0]
                         for table in ("pay_inbox","pay_trade","fulfillment_outbox"))

        result = subprocess.run(["java","--class-path",str(jars / "*"),str(HERE / "VerifySigned.java")],
                                check=False, timeout=28, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError("fixture SDK failed: " + result.stderr[-1500:])
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        assert counts() == (0,0,0)
        assert rows[:6] == [
            ["changed_after_signing","BAD_SIGNATURE"], ["different_signing_key","BAD_SIGNATURE"],
            ["signed_other_app","WRONG_ACCOUNT"], ["signed_other_seller","WRONG_ACCOUNT"],
            ["signed_waiting","NOT_CAPTURE_STATUS"], ["signed_fractional_cent","INVALID_EVIDENCE"],
        ]
        assert [r[0] for r in rows[6:]] == [
            "signed_wrong_amount","signed_other_order","correct","correct_replay","correct_new_notice",
        ]
        checks = [
            ("AMOUNT_OR_CURRENCY_MISMATCH",(0,0,0)), ("UNMATCHED_ORDER",(0,0,0)),
            ("FIRST_PAYMENT",(1,1,1)), ("SAME_NOTIFICATION",(1,1,1)), ("SAME_TRADE",(2,1,1)),
        ]
        for fields, (outcome, totals) in zip(rows[6:], checks, strict=True):
            _, marker, order, notification, trade, amount = fields
            assert marker == "CAPTURE"
            notice = Capture(b"alipay", b"2088000000000001", notification.encode("ascii"),
                             int(order), trade.encode("ascii"), b"CNY", int(amount))
            assert process(write, notice) == outcome, (fields, outcome)
            assert counts() == totals
        assert sql(observer, "SELECT id,state FROM sale_order ORDER BY id") == ((801,"PAID"),(802,"PENDING"))
        assert sql(observer, "SELECT order_id,amount_minor FROM pay_trade") == ((801,1990),)
        print("EasySDK: two invalid signatures and four signed ineligible notices never enter capture")
        print("MySQL: signed wrong amount / other merchant order leave inbox, trade and outbox empty")
        print("signed match and replay: 2 notices, 1 transaction, 1 outbox; merchant B stays pending")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    server, base, lib, jars = (Path(p).resolve() for p in sys.argv[1:])
    fixture["main"](server, base, lib, exercise=partial(exercise, jars=jars))
