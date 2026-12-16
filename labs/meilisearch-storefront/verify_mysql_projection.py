"""Latest-source reconciliation for one serialized Meilisearch publisher."""
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from urllib.parse import quote
import signal
import sys

import pymysql

from verify import main as meili_main, verify, wait_for_task

HERE = Path(__file__).resolve().parent
spec = spec_from_file_location("mysql_fixture", HERE.parent / "mysql-commission-settlement/verify.py")
mysql = module_from_spec(spec)
spec.loader.exec_module(mysql)
sql = mysql.execute


def write_catalog(db, sku, revision, title):
    with mysql.tx(db):
        rows = sql(db, "SELECT revision,title FROM catalog_title WHERE sku=%s FOR UPDATE", (sku,))
        if rows:
            previous, current = rows[0]
            if revision < previous:
                return "STALE"
            if revision == previous:
                return "REPLAY" if title == current else "CONFLICT"
            sql(db, "UPDATE catalog_title SET revision=%s,title=%s WHERE sku=%s", (revision,title,sku))
        else:
            sql(db, "INSERT INTO catalog_title VALUES (%s,%s,%s)", (sku,revision,title))
    return "RECORDED"


def dirty(db):
    return sql(db, """SELECT c.sku FROM catalog_title c LEFT JOIN search_progress s USING (sku)
                      WHERE c.revision>COALESCE(s.applied,0) ORDER BY c.sku""")


def reconcile(db, api, sku, *, submit=wait_for_task, after_task=lambda: None):
    # The message is merely a wake-up key. Never forward its old full payload.
    # Precisely one serialized worker may send tasks to this index in this lab.
    rows = sql(db, """SELECT c.revision,c.title,COALESCE(s.applied,0)
                      FROM catalog_title c LEFT JOIN search_progress s USING (sku)
                      WHERE c.sku=%s""", (sku,))
    if not rows or rows[0][0] <= rows[0][2]:
        return "CURRENT"
    revision, title, _ = rows[0]
    if title is None:
        submit(api, "DELETE", "/indexes/catalog/documents/" + quote(sku,safe=""), None)
    else:
        submit(api, "POST", "/indexes/catalog/documents", [
            dict(id=sku,title=title,revision=revision),
        ])
    after_task()
    # Never mark whatever version happens to be current NOW as applied.
    sql(db, """INSERT INTO search_progress VALUES (%s,%s) AS saved
               ON DUPLICATE KEY UPDATE applied=GREATEST(search_progress.applied,saved.applied)""",
        (sku,revision))
    return "APPLIED"


def exercise(api, cfg):
    # Keep original marketplace filter/sort regression in the real same engine.
    assert api("GET", "/version")["pkgVersion"] == "1.58.0"
    verify(api)
    wait_for_task(api, "POST", "/indexes", {"uid":"catalog", "primaryKey":"id"})
    wait_for_task(api, "PATCH", "/indexes/catalog/settings",
                  {"searchableAttributes":["title"], "typoTolerance":{"enabled":False}})
    with closing(pymysql.connect(**cfg)) as writer:
        assert sql(writer, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(writer, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(writer, "CREATE DATABASE meili_catalog_lab")
        writer.select_db("meili_catalog_lab")
        for stmt in (HERE / "mysql-projection.sql").read_text().split(";"):
            if stmt.strip():
                sql(writer,stmt)
        conf = cfg | {"database":"meili_catalog_lab"}

        def found(word):
            return {hit["id"] for hit in api("POST", "/indexes/catalog/search", {"q":word})["hits"]}

        assert write_catalog(writer,"sku101",1,"USB charger") == "RECORDED"
        assert write_catalog(writer,"sku102",1,"desk charger") == "RECORDED"
        with closing(pymysql.connect(**conf)) as worker:
            assert dirty(worker) == (("sku101",),("sku102",))
            for (sku,) in dirty(worker):
                assert reconcile(worker,api,sku) == "APPLIED"
            assert found("charger") == {"sku101","sku102"}
            assert write_catalog(writer,"sku101",2,"compact adapter") == "RECORDED"

            def invalid_task(api, method, path, _):
                return wait_for_task(api,method,path,[{"title":"missing primary key"}])

            try:
                reconcile(worker,api,"sku101",submit=invalid_task)
            except RuntimeError as exc:
                assert " failed:" in str(exc), exc
            else:
                raise AssertionError("the malformed async document task should fail")
            assert found("charger") == {"sku101","sku102"} and dirty(worker) == (("sku101",),)

            class LostReceipt(Exception):
                pass

            def no_local_receipt():
                assert write_catalog(writer,"sku101",3,None) == "RECORDED"
                raise LostReceipt

            try:
                reconcile(worker,api,"sku101",after_task=no_local_receipt)
            except LostReceipt:
                pass
            else:
                raise AssertionError("fault after indexing did not fire")
            assert found("adapter") == {"sku101"}
            assert sql(worker,"SELECT applied FROM search_progress WHERE sku='sku101'") == ((1,),)

        # A fresh worker scans durable source state, not a volatile message queue.
        with closing(pymysql.connect(**conf)) as resumed:
            assert dirty(resumed) == (("sku101",),)
            assert reconcile(resumed,api,"sku101") == "APPLIED"  # current revision is tombstone
            assert found("adapter") == set() and found("charger") == {"sku102"}
            assert write_catalog(writer,"sku101",2,"compact adapter") == "STALE"
            assert write_catalog(writer,"sku101",3,"incorrect revive") == "CONFLICT"
            assert reconcile(resumed,api,"sku101") == "CURRENT"
            assert found("adapter") == set() and not dirty(resumed)
            assert write_catalog(writer,"sku101",4,"bright lamp") == "RECORDED"
            assert reconcile(resumed,api,"sku101") == "APPLIED"
            assert found("lamp") == {"sku101"} and found("charger") == {"sku102"}
            assert sql(resumed,"SELECT applied FROM search_progress WHERE sku='sku101'") == ((4,),)
    print("real failed search task left cursor at old revision; after task success but before cursor, new connection indexed latest tombstone")
    print("late old rename cannot revive deleted SKU; only explicit newer revision reappears; other charger remains")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig,mysql.interrupt)
    mysqld, base, aio, meili = (Path(x).resolve() for x in sys.argv[1:])
    mysql.main(mysqld,base,aio,exercise=lambda cfg,_: meili_main(
        exercise=lambda api: exercise(api,cfg),argv=["--meilisearch",str(meili)]))
