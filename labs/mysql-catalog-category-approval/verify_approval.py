import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue

import pymysql
import sklearn

from approval import capture, confirm, query, stage
from verify import interrupt, main


HERE = Path(__file__).resolve().parent
STALE = ("STALE_PREVIEW", None)


def exercise(cfg, _):
    def connect():
        return closing(pymysql.connect(**cfg, database="catalog_review"))

    with closing(pymysql.connect(**cfg)) as setup:
        for sql in (HERE / "schema.sql").read_text(encoding="utf-8").split(";"):
            if sql.strip():
                query(setup, sql)

    with connect() as db:
        assert sklearn.__version__ == "1.8.0"
        version = query(db, "SELECT VERSION()")[0][0]
        assert version == "8.0.46"
        assert query(db, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        assert confirm(db, 999) == ("UNKNOWN_PREVIEW", None)

        # Capture precedes inference: even a preview persisted after this edit
        # must retain the old input revision.
        original = capture(db, 1)
        query(db, "UPDATE product SET title='球星签名收藏卡礼盒',rev=rev+1 WHERE id=1")
        assert stage(db, 11, original) == "cards"
        assert confirm(db, 11) == STALE
        assert query(db, "SELECT rev,category FROM product") == ((5, None),)
        print("title change during inference: old rev 4 rejected; current rev 5 unclassified")

        assert stage(db, 12, capture(db, 1)) == "cards"
        query(db, "UPDATE category_rule SET parent_code='memorabilia',rule_rev=8 WHERE code='cards'")
        assert query(db, "SELECT active FROM category_rule WHERE code='cards'") == ((1,),)
        assert confirm(db, 12) == STALE
        assert stage(db, 13, capture(db, 1)) == "cards"
        query(db, "UPDATE category_rule SET active=FALSE,rule_rev=9 WHERE code='cards'")
        assert confirm(db, 13) == ("CATEGORY_DISABLED", None)
        print("same active category at a different path: rejected; disabled category: rejected")

        query(db, "UPDATE category_rule SET active=TRUE,rule_rev=10 WHERE code='cards'")
        assert stage(db, 14, capture(db, 1)) == "cards"

        # A concurrent material edit holds the exact category row, so approval
        # must wait and evaluate the committed rule, not read an older snapshot.
        ids = Queue()

        def approve():
            with connect() as reviewer:
                query(reviewer, "SET SESSION innodb_lock_wait_timeout=8")
                ids.put(query(reviewer, "SELECT CONNECTION_ID()")[0][0])
                return confirm(reviewer, 14)

        with ThreadPoolExecutor(max_workers=1) as pool, connect() as editor:
            editor.begin()
            try:
                query(editor, "UPDATE category_rule SET parent_code='history',rule_rev=11 WHERE code='cards'")
                owner = query(editor, "SELECT CONNECTION_ID()")[0][0]
                pending = pool.submit(approve)
                waiter = ids.get(timeout=3)
                end = time.monotonic() + 4
                while not query(db, """
                    SELECT 1 FROM performance_schema.data_lock_waits w
                    JOIN performance_schema.threads r ON r.THREAD_ID=w.REQUESTING_THREAD_ID
                    JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                    JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
                      AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                    WHERE r.PROCESSLIST_ID=%s AND b.PROCESSLIST_ID=%s
                      AND l.OBJECT_SCHEMA='catalog_review' AND l.OBJECT_NAME='category_rule'
                      AND l.INDEX_NAME='PRIMARY' AND l.LOCK_TYPE='RECORD'
                """, (waiter, owner)):
                    if pending.done() or time.monotonic() >= end:
                        raise AssertionError("expected a real category row lock wait")
                    time.sleep(0.025)
                assert query(db, "SELECT rev,category FROM product") == ((5, None),)
                editor.commit()
            finally:
                editor.rollback()
            assert pending.result(timeout=5) == STALE
        assert query(db, "SELECT rev,category FROM product") == ((5, None),)
        print("observed category PRIMARY record wait; after edit committed, approval remained unwritten")

        assert stage(db, 15, capture(db, 1)) == "cards"
        assert stage(db, 16, capture(db, 1)) == "cards"
        query(db, "UPDATE category_rule SET rule_rev=2 WHERE code='beauty'")
        query(db, "UPDATE category_rule SET display_name='收藏球星卡' WHERE code='cards'")

        class Injected(Exception):
            pass

        def fail():
            raise Injected()

        try:
            confirm(db, 15, before_commit=fail)
        except Injected:
            pass
        else:
            raise AssertionError("rollback injection did not run")
        assert query(db, "SELECT rev,category FROM product") == ((5, None),)
        assert query(db, "SELECT COUNT(*) FROM preview WHERE approved_rev IS NOT NULL") == ((0,),)

        assert confirm(db, 15) == ("APPROVED", 6)
        assert confirm(db, 16) == STALE
        query(db, "UPDATE category_rule SET rule_rev=12 WHERE code='cards'")
        assert confirm(db, 15) == ("APPROVED", 6)
        assert query(db, "SELECT rev,category FROM product") == ((6, "cards"),)
        assert query(db, "SELECT id,approved_rev FROM preview WHERE approved_rev IS NOT NULL") == ((15, 6),)
        query(db, "INSERT INTO product VALUES (2,'服务器连接超时',1,NULL)")
        assert stage(db, 17, capture(db, 2)) == "REVIEW_LOW_SIMILARITY"
        assert confirm(db, 17) == ("UNKNOWN_PREVIEW", None)
        print(f"MySQL {version} TLS + scikit-learn {sklearn.__version__}: "
              "rollback left 0 receipts; fresh approval stored cards/rev 6 and one receipt; "
              "unrelated edit allowed; same preview replay returned rev 6; low score sent to review")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
