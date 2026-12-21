"""Kill the only indexing worker before/after its MySQL progress commit."""
from contextlib import closing, redirect_stdout
import json
from pathlib import Path
import selectors
import signal
import subprocess
import sys

import pymysql
from verify import local_api, main as meili_main, wait_for_task
from verify_mysql_projection import HERE, dirty, mysql, reconcile, sql, write_catalog


def worker():
    cfg, host, key, sku, stop = json.load(sys.stdin)

    def gate(label):
        print(label, flush=True)
        signal.pause()  # parent SIGKILL, not exception unwinding
        raise AssertionError("worker unexpectedly continued")

    with closing(pymysql.connect(**cfg)) as db:
        def submit(*args):
            with redirect_stdout(sys.stderr):
                wait_for_task(*args)

        result = reconcile(db, local_api(host, key), sku, submit=submit,
                           after_task=(lambda: gate("TASK_DONE")) if stop == "TASK_DONE"
                           else (lambda: None))
        if stop == "PROGRESS_DONE":
            assert result == "APPLIED"
            gate("PROGRESS_DONE")
        print(result, flush=True)


def exercise(api, host, key, cfg):
    assert api("GET", "/version")["pkgVersion"] == "1.58.0"
    wait_for_task(api, "POST", "/indexes", {"uid": "catalog", "primaryKey": "id"})
    wait_for_task(api, "PATCH", "/indexes/catalog/settings",
                  {"searchableAttributes": ["title"], "typoTolerance": {"enabled": False}})
    with closing(pymysql.connect(**cfg)) as db:
        assert sql(db, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(db, "CREATE DATABASE meili_crash_lab")
        db.select_db("meili_crash_lab")
        for stmt in (HERE / "mysql-projection.sql").read_text().split(";"):
            if stmt.strip():
                sql(db, stmt)
        config = cfg | {"database": "meili_crash_lab"}
        sku = "sku101"

        def child(stop=None, inspect=lambda: None):
            with subprocess.Popen([sys.executable, "-B", __file__, "--child"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True) as process:
                try:
                    json.dump([config, host, key, sku, stop], process.stdin)
                    process.stdin.close()
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout, selectors.EVENT_READ)
                        assert selector.select(timeout=25), "child did not reach checkpoint"
                        result = process.stdout.readline().strip()
                    if stop:
                        assert result == stop and process.poll() is None, result
                        inspect()  # check from independent connections before stopping worker
                        process.kill()
                        assert process.wait(timeout=4) == -signal.SIGKILL
                    else:
                        assert process.wait(timeout=4) == 0
                    return result
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=4)

        def found(word):
            hits = api("POST", "/indexes/catalog/search", {"q": word})["hits"]
            return [(h["id"], h["revision"]) for h in hits]

        def progress():
            return sql(db, "SELECT applied FROM search_progress WHERE sku=%s", (sku,))

        assert write_catalog(db, sku, 1, "charger") == "RECORDED"
        assert write_catalog(db, "sku102", 1, "desk charger") == "RECORDED"
        assert child() == "APPLIED"
        assert reconcile(db, api, "sku102") == "APPLIED"
        assert sorted(found("charger")) == [("sku101", 1), ("sku102", 1)]

        assert write_catalog(db, sku, 2, "adapter") == "RECORDED"

        def task_done():
            assert found("adapter") == [(sku, 2)]
            assert progress() == ((1,),)

        child("TASK_DONE", task_done)
        assert dirty(db) == ((sku,),)
        assert child() == "APPLIED"  # same version replaces same key, not another document
        assert found("adapter") == [(sku, 2)] and progress() == ((2,),)
        print("SIGKILL after task: replayed revision 2, one document, progress 1 -> 2")

        assert write_catalog(db, sku, 3, "wall adapter") == "RECORDED"

        def latest_tombstone():
            assert found("adapter") == [(sku, 3)] and progress() == ((2,),)
            assert write_catalog(db, sku, 4, None) == "RECORDED"

        child("TASK_DONE", latest_tombstone)
        assert dirty(db) == ((sku,),)
        before = api("GET", "/tasks?indexUids=catalog")["total"]
        assert child() == "APPLIED"
        tasks = api("GET", "/tasks?indexUids=catalog")
        assert tasks["total"] == before + 1 and tasks["results"][0]["type"] == "documentDeletion"
        assert progress() == ((4,),) and found("adapter") == []
        assert found("charger") == [("sku102", 1)]
        print("SIGKILL with newer source tombstone: applied 4, never resubmitted 3, other SKU unaffected")

        assert write_catalog(db, sku, 5, "lamp") == "RECORDED"

        def progress_done():
            assert progress() == ((5,),) and found("lamp") == [(sku, 5)]

        child("PROGRESS_DONE", progress_done)
        total = api("GET", "/tasks?indexUids=catalog")["total"]
        assert not dirty(db) and child() == "CURRENT"
        assert api("GET", "/tasks?indexUids=catalog")["total"] == total
        assert progress() == ((5,),) and found("lamp") == [(sku, 5)]
        print("SIGKILL after progress commit: clean restart, no extra Meilisearch task")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without optimization; assertions required")
    if sys.argv[1:] == ["--child"]:
        worker()
    else:
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, mysql.interrupt)
        mysqld, base, aio, meili = (Path(x).resolve() for x in sys.argv[1:])
        mysql.main(mysqld, base, aio, exercise=lambda cfg, _: meili_main(
            exercise=lambda api, host, key: exercise(api, host, key, cfg),
            argv=["--meilisearch", str(meili)], with_endpoint=True))
