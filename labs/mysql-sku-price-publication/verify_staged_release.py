from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from queue import Queue
import signal
import sys

import pymysql

from refund_adjustment import wait_on_primary
from staged_release import fingerprint, listing, publish, seal, stage
from verify import execute, interrupt, main, tx


def exercise(config, _data):
    with closing(pymysql.connect(**config)) as setup:
        execute(setup, "CREATE DATABASE staged_listing")
    cfg = dict(config, database="staged_listing")
    with (closing(pymysql.connect(**cfg)) as db, closing(pymysql.connect(**cfg)) as reader,
            closing(pymysql.connect(**cfg)) as old_reader):
        for sql in filter(str.strip, Path(__file__).with_name("staged-release.sql").read_text().split(";")):
            execute(db, sql)

        def define(release, base, data):
            count, digest = fingerprint(data)
            execute(db, "INSERT INTO listing_draft(id,expected_active,expected_count,expected_sha) VALUES(%s,%s,%s,%s)",
                    (release, base, count, digest))

        first = [(1, 10, 500), (2, 20, 700), (3, 10, None)]
        target = [(1, 20, 900), (2, 10, 800), (3, 30, None), (4, 40, 0)]
        # Extra batches cross a validation page without changing the four visible SPU prices.
        target += [(k, 10, 9900) for k in range(5, 285)]
        define(1, 0, first)
        assert stage(db, 1, first) == "STAGED" and seal(db, 1) == "SEALED"
        with tx(db):
            execute(db, "UPDATE listing_draft SET state='PUBLISHED' WHERE id=1")
            execute(db, "INSERT INTO listing_pointer VALUES(1,1)")
        original = ((1, 10, 500), (1, 20, 700))
        newer = ((2, 10, 800), (2, 20, 900), (2, 30, None), (2, 40, 0))
        assert listing(reader) == original

        define(2, 1, target)
        define(3, 1, [(1, 20, 1000)])
        define(4, 1, [(7, 10, 170), (8, 20, 180)])
        assert stage(db, 4, [(7, 10, 170), (9, 20, 180)]) == "STAGED"
        assert seal(db, 4) == "MANIFEST_MISMATCH" and publish(db, 4) == "NOT_SEALED"
        assert stage(db, 2, target[:2]) == "STAGED"
        assert seal(db, 2) == "MANIFEST_MISMATCH" and publish(db, 2) == "NOT_SEALED"
        assert stage(db, 2, target[:2]) == "STAGED"
        try:
            stage(db, 2, [target[2], (1, 20, 901)])
        except ValueError as exc:
            assert "different content" in str(exc)
        else:
            raise AssertionError("conflicting SKU was accepted")
        assert execute(reader, "SELECT COUNT(*) FROM listing_row WHERE release_id=2") == ((2,),)
        for i in range(2, len(target), 25):
            assert stage(db, 2, target[i:i+25]) == "STAGED"
            assert listing(reader) == original
        assert seal(db, 2) == "SEALED" and stage(db, 2, [(800, 10, 10)]) == "FROZEN"
        assert stage(db, 3, [(1, 20, 1000)]) == "STAGED" and seal(db, 3) == "SEALED"

        def abort():
            assert listing(reader) == original
            raise RuntimeError("injected after pointer update")

        try:
            publish(db, 2, before_commit=abort)
        except RuntimeError as exc:
            assert str(exc) == "injected after pointer update"
        else:
            raise AssertionError("pointer update did not roll back")
        assert listing(reader) == original
        print("Draft chunks hidden; partial and equal-count wrong SKU cannot seal; pointer rollback retains old prices.")

        execute(old_reader, "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        with tx(old_reader), ThreadPoolExecutor(max_workers=1) as pool:
            assert listing(old_reader) == original
            ids = Queue()
            pending = []
            owner = execute(db, "SELECT CONNECTION_ID()")[0][0]

            def rival():
                with closing(pymysql.connect(**cfg)) as other:
                    ids.put(execute(other, "SELECT CONNECTION_ID()")[0][0])
                    return publish(other, 3)

            def hold():
                contender = pool.submit(rival)
                pending.append(contender)
                wait_on_primary(reader, ids.get(timeout=4), owner, "listing_pointer", contender)
                assert listing(reader) == original

            assert publish(db, 2, before_commit=hold) == "PUBLISHED"
            assert pending[0].result(timeout=5) == "STALE_BASE"
            assert listing(old_reader) == original
            assert listing(reader) == newer
        assert listing(old_reader) == newer
        assert publish(db, 2) == "REPLAY"
        assert execute(reader, "SELECT id,state FROM listing_draft ORDER BY id") == (
            (1, "PUBLISHED"), (2, "PUBLISHED"), (3, "SEALED"), (4, "BUILDING"))
        print("Real pointer lock wait: rival stale; new listing 800/900/NULL/0, old RR transaction kept 500/700.")
        print("MySQL", execute(reader, "SELECT VERSION()")[0][0])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=exercise)
