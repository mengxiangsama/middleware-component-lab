"""Actual MySQL key semantics and synthetic payment reconciliation (no gateway)."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import signal
import sys

from verify import Capture, HERE, connect, fixture, insert_or_duplicate, process, sql


def install(conn, schema):
    for stmt in filter(str.strip, schema.split(";")):
        sql(conn, stmt)


def exercise(config, _data):
    with closing(connect(config)) as admin:
        assert sql(admin, "SELECT VERSION(),@@default_storage_engine") == (("8.0.46", "InnoDB"),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE opaque_pay_keys CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    cfg = dict(config, database="opaque_pay_keys")
    with closing(connect(cfg)) as writer, closing(connect(cfg)) as observer:
        install(writer, (HERE/"schema.sql").read_text())
        sql(writer, """CREATE TABLE legacy_trade (
                         merchant VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                         trade VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci NOT NULL,
                         order_id BIGINT NOT NULL, amount_minor BIGINT NOT NULL,
                         PRIMARY KEY (merchant,trade)
                         ) ENGINE=InnoDB""")
        sql(writer, """CREATE TABLE legacy_notification (
                         merchant VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                         notification VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci NOT NULL,
                         raw_trade VARBINARY(64) NOT NULL,
                         PRIMARY KEY (merchant,notification)
                         ) ENGINE=InnoDB""")
        assert sql(observer, """SELECT COLLATION_NAME,PAD_ATTRIBUTE FROM information_schema.COLLATIONS
                               WHERE COLLATION_NAME IN ('utf8mb4_general_ci','utf8mb4_0900_ai_ci')
                               ORDER BY COLLATION_NAME""") == (
            ("utf8mb4_0900_ai_ci","NO PAD"),("utf8mb4_general_ci","PAD SPACE"))
        assert sql(observer, """SELECT
             _utf8mb4'T-X9' COLLATE utf8mb4_0900_ai_ci = _utf8mb4'T-x9',
             _utf8mb4'T-X9' COLLATE utf8mb4_general_ci = _utf8mb4'T-X9 ',
             _utf8mb4'T-X9' COLLATE utf8mb4_0900_ai_ci = _utf8mb4'T-X9 '""") == ((1,1,0),)

        sql(writer, "INSERT INTO legacy_trade VALUES ('M1','T-X9',101,1990)")
        assert not insert_or_duplicate(writer, "INSERT INTO legacy_trade VALUES (%s,%s,%s,%s)",
                                       ("M1", "T-x9", 101, 1990))
        assert sql(observer, """SELECT trade,order_id,amount_minor FROM legacy_trade
                                 WHERE merchant=%s AND trade=%s""", ("M1", "T-x9")) == (
            ("T-X9",101,1990),)
        # Applying equality on merchant, order and amount after that collision
        # wrongly concludes that the second payment is only a replay.
        sql(writer, "INSERT INTO legacy_notification VALUES ('M1','N-X9','T-X9')")
        assert not insert_or_duplicate(writer, "INSERT INTO legacy_notification VALUES (%s,%s,%s)",
                                       ("M1","N-x9",b"T-x9"))
        assert sql(observer, "SELECT raw_trade FROM legacy_notification WHERE merchant=%s AND notification=%s",
                   ("M1","N-x9")) == ((b"T-X9",),)
        print("legacy case-insensitive indexes: lower-case trade and notification both collide; lower key reads upper row")

        sql(writer, """INSERT INTO sale_order(id,channel,merchant,currency,expected_minor) VALUES
                       (101,'sandbox','M1','CNY',1990),(102,'sandbox','M1','CNY',1990),
                       (103,'sandbox','M2','CNY',1990)""")
        first = Capture(b"sandbox", b"M1", b"N-X9", 101, b"T-X9", b"CNY", 1990)
        distinct = replace(first, notification=b"N-x9", trade=b"T-x9")
        separately_named_notice = replace(first, notification=b"N-alt")
        assert process(writer, first) == "FIRST_PAYMENT"
        assert process(writer, distinct) == "PENDING_REVIEW"
        assert process(writer, first) == process(writer, distinct) == "SAME_NOTIFICATION"
        assert process(writer, separately_named_notice) == "SAME_TRADE"
        assert process(writer, replace(first, trade=distinct.trade)) == "NOTIFICATION_CONFLICT"
        assert process(writer, replace(distinct, order_id=102, notification=b"N-other-order")) == "TRADE_BINDING_CONFLICT"
        assert process(writer, replace(first, merchant=b"M2",order_id=103)) == "FIRST_PAYMENT"
        assert sql(observer, "SELECT id,state FROM sale_order ORDER BY id") == (
            (101,"PAID"),(102,"PENDING"),(103,"PAID"))
        assert sql(observer, "SELECT merchant,trade,order_id,outcome FROM pay_trade ORDER BY merchant,trade") == (
            (b"M1",b"T-X9",101,"FIRST_PAYMENT"),
            (b"M1",b"T-x9",101,"PENDING_REVIEW"),
            (b"M2",b"T-X9",103,"FIRST_PAYMENT"))
        assert sql(observer, "SELECT order_id,trade FROM fulfillment_outbox ORDER BY order_id") == (
            (101,b"T-X9"),(103,b"T-X9"))
        assert sql(observer, "SELECT COUNT(*) FROM pay_inbox") == ((4,),)
        print("opaque keys: separate local trade/review, one outbox on original order; exact replay and merchant scope retained")
        print("PAD SPACE and NO PAD differ; do not infer key equality from the display or the character set alone")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, fixture["interrupt"])
    fixture["main"](*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
