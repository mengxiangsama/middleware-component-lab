from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys

from openpyxl import Workbook
import pymysql

from mysql_scoped_waybill import WaybillConflict, register
from refund_adjustment import wait_on_primary
from verify import execute as sql, interrupt, main

HERE = Path(__file__).resolve().parent


def exercise(config, data):
    with closing(pymysql.connect(**config)) as admin:
        sql(admin, "CREATE DATABASE waybill_lab")
    cfg = dict(config, database="waybill_lab")
    with (closing(pymysql.connect(**cfg)) as writer, closing(pymysql.connect(**cfg)) as see,
          ThreadPoolExecutor(max_workers=1) as pool):
        for stmt in filter(str.strip, (HERE / "mysql-scoped-waybill.sql").read_text().split(";")):
            sql(writer, stmt)
        sql(writer, """INSERT INTO approved_import_account VALUES
                       ('supplier','fast','alpha'),('supplier','fast','beta'),('supplier','other','alpha'),
                       ('peer','fast','alpha')""")

        def workbook(name, records):
            path = data.parent / f"{name}.xlsx"
            book = Workbook()
            page = book.active
            page.title = "shipments"
            page.append(("shipment_id", "quantity"))
            for record in records:
                page.append(record)
            book.save(path)
            book.close()
            return path

        records = [("000123", 2), ("000123", 3)]
        path = workbook("same-number", records)
        assert register(writer, b"supplier", b"missing", b"fast", b"unknown", path, records) == (
            "UNRECOGNIZED_ACCOUNT", None)
        for n, carrier, account in ((b"A", b"fast", b"alpha"), (b"B", b"fast", b"beta"), (b"C", b"other", b"alpha")):
            assert register(writer, b"supplier", n, carrier, account, path, records) == ("SAVED", (2, 5))
        assert register(writer, b"supplier", b"A", b"fast", b"beta", path, records) == ("REQUEST_CONFLICT", None)
        assert register(writer, b"supplier", b"A", b"fast", b"alpha", path, records) == ("REPLAY", (2, 5))
        assert sql(see, "SELECT COUNT(*),SUM(quantity) FROM scoped_import_line") == ((6, 15),)
        assert sql(see, "SELECT COUNT(*) FROM waybill_owner") == ((3,),)

        # Sorted "000001" acquires an ownership row before conflict at "000123".
        wrong = [("000001", 1), ("000123", 8)]
        try:
            register(writer, b"peer", b"other-supplier", b"fast", b"alpha", workbook("overlap", wrong), wrong)
        except WaybillConflict:
            pass
        else:
            raise AssertionError("shared carrier account duplicated across suppliers")
        assert sql(see, "SELECT 1 FROM waybill_owner WHERE tracking='000001'") == ()
        assert sql(see, "SELECT 1 FROM scoped_import WHERE supplier='peer'") == ()
        plain = [("123", 1)]
        assert register(writer, b"supplier", b"D", b"fast", b"alpha", workbook("plain", plain), plain) == ("SAVED", (1, 1))

        ids = Queue()
        futures = []
        owner = sql(writer, "SELECT CONNECTION_ID()")[0][0]
        race_data = [("009000", 7)]
        race_file = workbook("race", race_data)

        def contender():
            with closing(pymysql.connect(**cfg)) as db:
                ids.put(sql(db, "SELECT CONNECTION_ID()")[0][0])
                return register(db, b"peer", b"race-2", b"fast", b"alpha", race_file, race_data)

        def wait():
            pending = pool.submit(contender)
            futures.append(pending)
            wait_on_primary(see, ids.get(timeout=4), owner, "waybill_owner", pending)
            assert sql(see, "SELECT 1 FROM waybill_owner WHERE tracking='009000'") == ()

        assert register(writer, b"supplier", b"race-1", b"fast", b"alpha", race_file, race_data, staged=wait) == (
            "SAVED", (1, 7))
        try:
            futures[0].result(timeout=6)
        except WaybillConflict:
            pass
        else:
            raise AssertionError("concurrent same-account tracking accepted twice")
        assert sql(see, "SELECT COUNT(*),SUM(quantity) FROM scoped_import_line") == ((8, 23),)
        assert sql(see, "SELECT COUNT(*) FROM scoped_import") == ((5,),)
        assert sql(see, "SELECT COUNT(*) FROM waybill_owner") == ((5,),)
        # A:B alone still matches the plan. A second table at C4:D4 must not
        # be accepted, even as a replay of an already registered batch.
        extra = workbook("side-table", [*records, (None, None, "000999", 7)])
        for batch in (b"A", b"NEW"):
            try:
                register(writer, b"supplier", batch, b"fast", b"alpha", extra, records)
            except ValueError as exc:
                assert "shipments!C4: unexpected" in str(exc)
            else:
                raise AssertionError("ignored extra cells in a shipment workbook")
        assert sql(see, "SELECT COUNT(*),SUM(quantity) FROM scoped_import_line") == ((8, 23),)
        assert sql(see, "SELECT COUNT(*) FROM scoped_import") == ((5,),)
        assert register(writer, b"supplier", b"A", b"fast", b"alpha", path, records) == (
            "REPLAY", (2, 5))
        print("PASS MySQL width: C4 rejected on old/new batch, 5 receipts/8 rows/23 pieces, clean replay")
        print("One XLSX number 000123 accepted in 3 carrier/account scopes; 6 rows, 15 pieces with same-batch lines retained.")
        print("Same account: cross-supplier conflict rolled back; 123 preserved separately; two writers waited on MySQL PK, one won.")
        print("MySQL", sql(see, "SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
