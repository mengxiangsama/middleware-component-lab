"""Real InnoDB transactions. Leave one COMMIT response unread on the publishing client."""
from contextlib import closing
from datetime import date
from pathlib import Path
import time

import pymysql
from pymysql.constants import COMMAND

from consumption_snapshot import SnapshotUnavailable, first_page, page
from publication import provision, published_rows, record_purchase
from publication_receipt import (
    Publication, TaskConflict, _attempt, _key, find_publication, publish_once,
)
from retention import WINDOW, VersionChanged, collect_locked, current, head_locked, mysql_utc
from verify import execute, tx


def receipts(db):
    return execute(db, """SELECT task_id,inviter,month_start,expected_version,published_version
                          FROM spend_publication_receipt ORDER BY task_id""")


def capture(db, scope):
    return current(db, scope), published_rows(db, scope), receipts(db)


def start(db, scope, bounds, request):
    key = _key(scope, request["task_id"], request["expected_version"])
    execute(db, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    db.begin()
    result = _attempt(db, scope, bounds, key, request["expected_version"])
    assert not result.replayed
    return result.version


def expect_error(error_type, call, *args, **kwargs):
    try:
        call(*args, **kwargs)
    except error_type as error:
        return error
    raise AssertionError(f"expected {error_type.__name__}")


def check_receipts(cfg, month, bounds):
    scope, other = (7, month), (8, month)
    first = dict(task_id="job-a", expected_version=None)
    with closing(pymysql.connect(**cfg)) as observer:
        assert observer.get_autocommit()
        execute(observer, Path(__file__).with_name("publication_receipt.sql").read_text())
        provision(observer, scope, 71)
        provision(observer, other, 81)
        initial, replay = publish_once(cfg, scope, bounds, **first)
        assert not replay and first_page(cfg, *scope) == (initial, 1, False, [(71, 0, 0, "PENDING")])
        assert receipts(observer) == ((b"job-a", *scope, None, initial),)
        record_purchase(observer, scope, 71, bounds)
        request = dict(task_id="job-b", expected_version=initial)
        original = capture(observer, scope)

        # Closing a session without sending COMMIT must not leave a false receipt.
        with closing(pymysql.connect(**cfg)) as writer:
            draft = start(writer, scope, bounds, request)
            assert current(writer, scope) == draft and len(receipts(writer)) == 2
            weak = dict(cfg, init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
            with closing(pymysql.connect(**weak)) as naive:
                assert execute(naive, "SELECT @@transaction_isolation") == (("READ-UNCOMMITTED",),)
                assert receipts(naive) == original[2] + ((b"job-b", *scope, initial, draft),)
            assert find_publication(weak, scope, **request) is None
            print("PASS isolation: READ UNCOMMITTED saw draft receipt, read-only READ COMMITTED found none")
            assert find_publication(cfg, scope, **request) is None
            assert capture(observer, scope) == original
            error = expect_error(pymysql.err.OperationalError, publish_once, cfg, scope, bounds, **request)
            assert error.args[0] == 3572
        # Wait for the old session to release the head, without guessing at a sleep duration.
        execute(observer, "SET SESSION innodb_lock_wait_timeout=4")
        with tx(observer):
            assert head_locked(observer, scope) == initial
        assert capture(observer, scope) == original
        assert find_publication(cfg, scope, **request) is None
        print("PASS before COMMIT: invisible draft, retry busy 3572, disconnect left original and one receipt")

        execute(observer, """CREATE TRIGGER fail_receipt AFTER INSERT ON spend_publication_receipt
                            FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='receipt rejected'""")
        try:
            error = expect_error(pymysql.MySQLError, publish_once, cfg, scope, bounds, **request)
            assert error.args == (1644, "receipt rejected")
        finally:
            execute(observer, "DROP TRIGGER fail_receipt")
        assert capture(observer, scope) == original
        assert first_page(cfg, *scope) == (initial, 1, False, [(71, 0, 0, "PENDING")])
        print("PASS receipt rejected: 1644, no draft, no pointer change, original not retired")

        with closing(pymysql.connect(**cfg)) as writer:
            winner = start(writer, scope, bounds, request)
            assert winner != draft and capture(observer, scope) == original
            # A different head can be locked, but both requests need the same global task key.
            collision = dict(task_id=request["task_id"], expected_version=None)
            assert find_publication(cfg, other, **collision) is None
            short_wait = dict(cfg, init_command="SET SESSION innodb_lock_wait_timeout=1")
            error = expect_error(pymysql.err.OperationalError, publish_once, short_wait,
                                 other, bounds, **collision)
            assert error.args[0] == 1205
            assert current(observer, other) is None and not published_rows(observer, other)
            assert not execute(observer, "SELECT 1 FROM spend_snapshot_row WHERE invitee=81")
            assert capture(observer, scope) == original
            print("PASS cross-scope collision: 1205 on pending job-b, other head empty, no orphan rows")

            # Test only: send exactly the first half of PyMySQL 1.1.2 commit().
            # Do not call _read_ok_packet() or issue another query on this connection.
            writer._execute_command(COMMAND.COM_QUERY, "COMMIT")
            deadline = time.monotonic() + 4
            while len(receipts(observer)) == 1:
                if time.monotonic() >= deadline:
                    raise AssertionError("commit did not become visible to independent observer")
                time.sleep(.02)
            assert receipts(observer) == original[2] + ((b"job-b", *scope, initial, winner),)
            assert current(observer, scope) == winner
            assert first_page(cfg, *scope) == (winner, 1, True, [(71, 99, 0, "SPENT")])
        assert not writer.open
        expect_error(TaskConflict, publish_once, cfg, other, bounds, **collision)
        assert find_publication(cfg, scope, **request) == winner
        assert find_publication(weak, scope, **request) == winner
        committed = capture(observer, scope)
        assert len(committed[1]) == 2 and committed[1][0][1] is not None
        assert publish_once(cfg, scope, bounds, **request) == Publication(winner, True)
        assert capture(observer, scope) == committed
        print("PASS unread COMMIT: observer saw SPENT 99/0, job-b replay returned its version, two snapshots")

        # The same new head is visible to a losing job. It is not proof of that job's success.
        loser = dict(task_id="job-loser", expected_version=initial)
        assert find_publication(cfg, scope, **loser) is None
        expect_error(VersionChanged, publish_once, cfg, scope, bounds, **loser)
        assert find_publication(cfg, scope, **loser) is None
        for target, expected in ((scope, None), (scope, winner), (other, initial),
                                 ((7, date(2027, 1, 1)), initial)):
            bad = dict(task_id="job-b", expected_version=expected)
            if target[1] != month:
                execute(observer, "INSERT INTO spend_current VALUES (%s,%s,NULL)", target)
            expect_error(TaskConflict, find_publication, cfg, target, **bad)
            expect_error(TaskConflict, publish_once, cfg, target, bounds, **bad)
            if target != scope:
                assert current(observer, target) is None and not published_rows(observer, target)
        for bad_id in ("", "a" * 65, "job-b ", 1):
            expect_error(ValueError, publish_once, cfg, scope, bounds,
                         task_id=bad_id, expected_version=winner)
        assert capture(observer, scope) == committed
        print("PASS attribution: competing job has no receipt, stale attempt refused, changed scope/head rejected")

        # A new job publishes a genuinely different list while the old one is still retrievable.
        execute(observer, "INSERT INTO paid_event VALUES ('BOX',2071,7,71,%s,200,2)", (bounds(month)[0],))
        latest, replay = publish_once(cfg, scope, bounds, task_id="job-c", expected_version=winner)
        assert not replay and latest != winner
        assert first_page(cfg, *scope) == (latest, 1, True, [(71, 299, 2, "SPENT")])
        assert page(cfg, *scope, winner) == (1, True, [(71, 99, 0, "SPENT")])
        before_gc = capture(observer, scope)
        assert publish_once(cfg, scope, bounds, **request) == Publication(winner, True)
        assert capture(observer, scope) == before_gc
        assert before_gc[2] == committed[2] + ((b"job-c", *scope, winner, latest),)
        print("PASS superseded: job-b still owns 99/0, job-c serves 299/2, retirement times unchanged")

        # Advance the collector's cutoff only. Neither receipt references the snapshot by FK.
        with tx(observer):
            cutoff = mysql_utc(observer) + WINDOW
            for version in (initial, winner):
                assert collect_locked(observer, scope, version, lambda _: cutoff) == "deleted"
        saved = capture(observer, scope)
        assert saved[0] == latest and saved[1] == ((latest, None, 1, 71, 299, 2, "SPENT"),)
        assert saved[2] == before_gc[2]
        for task, version in ((first, initial), (request, winner)):
            assert find_publication(cfg, scope, **task) == version
            assert publish_once(cfg, scope, bounds, **task) == Publication(version, True)
            expect_error(SnapshotUnavailable, page, cfg, *scope, version)
        assert capture(observer, scope) == saved
        assert first_page(cfg, *scope) == (latest, 1, True, [(71, 299, 2, "SPENT")])
        print("PASS collected: two old pages unavailable, three receipts intact, one current 299/2 snapshot")
