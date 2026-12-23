"""Small XLSX export: freeze rows before queuing, publish once, download original bytes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import multiprocessing
from pathlib import Path
from queue import Queue
import signal
import sys
from threading import Event

from openpyxl import Workbook, load_workbook
import pymysql

from refund_adjustment import sql, wait_on_primary
from verify import interrupt, main

MAX_ROWS = 5000
MAX_BYTES = 1024 * 1024
LOCK_JOB = "SELECT warehouse_id FROM export_job WHERE job_id=%s FOR UPDATE"


class InjectedFailure(Exception):
    pass


def freeze(config, job, warehouse, selected=None, *, opened=None, after_freeze=None):
    """Call after authorization. None means all; an empty selection means no rows."""
    if selected is None:
        ids, key = None, b"v1:all"
    else:
        if len(selected) > 500:
            raise ValueError("at most 500 selected IDs")
        if any(type(value) is not int or not 0 < value < 2**63 for value in selected):
            raise ValueError("selection must contain positive signed BIGINT IDs")
        ids = sorted(set(selected))
        key = ("v1:selected:" + ",".join(map(str, ids))).encode("ascii")
    with closing(pymysql.connect(**config)) as db, db.cursor() as cur:
        if opened is not None:
            opened.put(db.thread_id())
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        db.begin()
        try:
            # A competing creator waits; a replay must not reread the live source.
            try:
                cur.execute("INSERT INTO export_job (job_id,warehouse_id,selection_key) VALUES (%s,%s,%s)",
                            (job,warehouse,key))
            except pymysql.err.IntegrityError as exc:
                if exc.args[0] != 1062:
                    raise
                original, = sql(db, "SELECT warehouse_id, selection_key FROM export_job "
                                       "WHERE job_id=%s FOR SHARE", (job,))
                db.rollback()
                return "EXISTING" if original == (warehouse,key) else "FILTER_CONFLICT"
            statement = """SELECT s.shipment_id,COALESCE(l.line_no,0),l.cent
                           FROM shipment s LEFT JOIN shipment_line l USING (shipment_id)
                           WHERE s.warehouse_id=%s"""
            params = (warehouse,)
            if ids:
                statement += " AND s.shipment_id IN (" + ",".join(["%s"] * len(ids)) + ")"
                params += tuple(ids)
            elif ids == []:
                statement += " AND 1=0"
            cur.execute(statement + " ORDER BY s.shipment_id,l.line_no LIMIT %s", (*params,MAX_ROWS+1))
            rows = cur.fetchall()
            if len(rows)>MAX_ROWS:
                db.rollback()
                return "TOO_LARGE"
            if rows:
                cur.executemany("INSERT INTO export_row VALUES (%s,%s,%s,%s)",
                                [(job,*row) for row in rows])
            if after_freeze is not None:
                after_freeze()
            db.commit()
            return "FROZEN"
        except BaseException:
            db.rollback()
            raise


def build(config, job, generator):
    with closing(pymysql.connect(**config)) as db:
        assert sql(db,"SELECT 1 FROM export_job WHERE job_id=%s",(job,))
        rows = sql(db,"SELECT shipment_id,line_no,cent FROM export_row "
                      "WHERE job_id=%s ORDER BY shipment_id,line_no",(job,))
    book = Workbook()
    book.properties.creator = generator
    sheet = book.active
    sheet.append(("shipment","line","cent"))
    for shipment,line,cent in rows:
        sheet.append((str(shipment),str(line) if line else None,cent))
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    payload = buffer.getvalue()
    if len(payload)>MAX_BYTES:
        raise ValueError("XLSX exceeds example limit")
    return payload


def publish(config, job, payload, *, opened=None, after_write=None):
    if not 0 < len(payload) <= MAX_BYTES:
        raise ValueError("invalid export size")
    with closing(pymysql.connect(**config)) as db:
        if opened is not None:
            opened.put(db.thread_id())
        db.begin()
        try:
            assert sql(db,LOCK_JOB,(job,))
            digest = sha256(payload).digest()
            with db.cursor() as cur:
                if cur.execute("UPDATE export_job SET byte_sha=%s,artifact=%s "
                               "WHERE job_id=%s AND artifact IS NULL",(digest,payload,job)) != 1:
                    db.rollback()
                    return "EXISTING"
            if after_write is not None:
                after_write()
            db.commit()
            return "PUBLISHED"
        except BaseException:
            db.rollback()
            raise


def download(config, job):
    # Real download paths must re-check caller and scope before looking up bytes.
    with closing(pymysql.connect(**config)) as db:
        row = sql(db,"SELECT byte_sha,artifact FROM export_job WHERE job_id=%s",(job,))
        if not row or row[0][0] is None:
            return None
        digest,payload = row[0]
        if sha256(payload).digest() != digest:
            raise ValueError("artifact checksum does not match")
        return payload


def read_rows(payload):
    workbook = load_workbook(BytesIO(payload), read_only=True)
    try:
        return tuple(workbook.active.values)
    finally:
        workbook.close()


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as db:
        sql(db,"CREATE DATABASE frozen_export")
    cfg = dict(cfg,database="frozen_export")
    with closing(pymysql.connect(**cfg)) as db, ThreadPoolExecutor(max_workers=2) as pool:
        for statement in Path(__file__).with_name("frozen-export.sql").read_text().split(";"):
            if statement.strip():
                sql(db,statement)
        sql(db,"INSERT INTO shipment VALUES (101,4),(102,4),(103,9)")
        sql(db,"INSERT INTO shipment_line VALUES (101,1,100),(101,2,250),(103,1,999)")
        assert freeze(cfg,10,4)=="FROZEN"
        sql(db,"UPDATE shipment_line SET cent=450 WHERE shipment_id=101 AND line_no=2")
        sql(db,"INSERT INTO shipment VALUES (104,4)")
        sql(db,"INSERT INTO shipment_line VALUES (104,1,700)")
        assert freeze(cfg,10,9)=="FILTER_CONFLICT"
        assert freeze(cfg,10,4)=="EXISTING"
        a,b=build(cfg,10,"Worker A"),build(cfg,10,"Worker B")
        expected=(("shipment","line","cent"),("101","1",100),("101","2",250),("102",None,None))
        assert a!=b and read_rows(a)==read_rows(b)==expected
        print("PASS frozen old XLSX has 2 orders (1 empty), total=350; live changes do not leak")

        def fail():
            raise InjectedFailure()

        try:
            publish(cfg,10,a,after_write=fail)
        except InjectedFailure:
            pass
        else:
            raise AssertionError("expected rollback before publishing")
        assert download(cfg,10) is None

        held,release=Event(),Event()
        ids_a,ids_b=Queue(),Queue()

        def hold():
            held.set()
            if not release.wait(8):
                raise TimeoutError("publisher was not released")

        first=pool.submit(publish,cfg,10,a,opened=ids_a,after_write=hold)
        try:
            assert held.wait(5)
            second=pool.submit(publish,cfg,10,b,opened=ids_b)
            wait_on_primary(db,ids_b.get(timeout=5),ids_a.get(timeout=5),"export_job",second)
            assert download(cfg,10) is None
        finally:
            release.set()
        assert first.result(timeout=5)=="PUBLISHED"
        assert second.result(timeout=5)=="EXISTING"
        assert download(cfg,10)==a
        print("PASS failed publication rolls back; concurrent Worker B cannot replace A bytes")

        # A clean process downloads the exact committed bytes, not another rendering.
        with multiprocessing.get_context("spawn").Pool(1) as reader:
            assert reader.apply_async(download,(cfg,10)).get(timeout=12)==a
        assert freeze(cfg,11,4)=="FROZEN"
        refreshed=read_rows(build(cfg,11,"new export"))
        assert refreshed==(("shipment","line","cent"),("101","1",100),("101","2",450),
                          ("102",None,None),("104","1",700))
        assert download(cfg,10)==a
        print("PASS new process downloads identical SHA; new request sees 3 orders, total=1250")
        with db.cursor() as cur:
            cur.executemany("INSERT INTO shipment VALUES (%s,8)",
                            [(10000+n,) for n in range(MAX_ROWS+1)])
        assert freeze(cfg,12,8)=="TOO_LARGE"
        assert not sql(db,"SELECT 1 FROM export_job WHERE job_id=12")
        assert not sql(db,"SELECT 1 FROM export_row WHERE job_id=12")
        print("PASS 5001 rows exceed bounded admission; neither job nor partial snapshot remains")
        # The second creator really waits on the first job ID with a different selection.
        held.clear()
        release.clear()
        first=pool.submit(freeze,cfg,13,4,[103,101,101],opened=ids_a,after_freeze=hold)
        try:
            assert held.wait(5)
            second=pool.submit(freeze,cfg,13,4,[102],opened=ids_b)
            wait_on_primary(db,ids_b.get(timeout=5),ids_a.get(timeout=5),"export_job",second)
        finally:
            release.set()
        assert first.result(timeout=5)=="FROZEN"
        assert second.result(timeout=5)=="FILTER_CONFLICT"
        # Live data changes between attempts; normalized set identifies the original job.
        sql(db,"UPDATE shipment_line SET cent=900 WHERE shipment_id=101 AND line_no=2")
        assert freeze(cfg,13,4,[101,103])=="EXISTING"
        assert freeze(cfg,13,4,[101])=="FILTER_CONFLICT"
        assert freeze(cfg,13,4)=="FILTER_CONFLICT"
        frozen = build(cfg,13,"selected export")
        assert read_rows(frozen)==(("shipment","line","cent"),("101","1",100),("101","2",450))
        assert publish(cfg,13,frozen)=="PUBLISHED" and download(cfg,13)==frozen
        assert freeze(cfg,14,4,[])=="FROZEN"
        empty = build(cfg,14,"empty selection")
        assert read_rows(empty)==(("shipment","line","cent"),)
        assert freeze(cfg,14,4,None)=="FILTER_CONFLICT"
        assert freeze(cfg,15,4,[101])=="FROZEN"
        assert read_rows(build(cfg,15,"new selection"))==(("shipment","line","cent"),
               ("101","1",100),("101","2",900))
        assert download(cfg,13)==frozen
        print("PASS selected XLSX retains 550 cents on [101]; cross-warehouse 103 excluded; "
              "different concurrent set conflicts; reordered duplicate set replays; "
              "explicit empty gives headers only; new selection reads 1000 cents")
        print("MySQL",sql(db,"SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]),exercise=exercise)
