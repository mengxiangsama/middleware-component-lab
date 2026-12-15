"""Competing publishers of the monthly spend list. Requires the existing retention schema."""
from contextlib import closing

import pymysql

from consumption_snapshot import first_page, page
from retention import VersionChanged, _publish_locked, head_locked, mysql_utc, publish_current
from verify import execute, tx


def provision(db, scope, member):
    execute(db, "INSERT INTO invitation VALUES (%s,%s)", (scope[0], member))
    execute(db, "INSERT INTO spend_current VALUES (%s,%s,NULL)", scope)


def record_purchase(db, scope, member, bounds):
    # The inputs commit independently of the publication transaction.
    with tx(db):
        execute(db, "INSERT INTO paid_event VALUES ('MALL',%s,%s,%s,%s,99,0)",
                (1000 + member, scope[0], member, bounds(scope[1])[0]))
        for channel in ("MALL", "BOX"):
            execute(db, "INSERT INTO monthly_source_ready VALUES (%s,%s,%s)", (*scope, channel))


def published_rows(db, scope):
    return execute(db, """SELECT h.version_id,h.retired_at,h.sources_ready,
                                 r.invitee,r.spent_cent,r.credit_cent,r.spend_status
                          FROM spend_snapshot h LEFT JOIN spend_snapshot_row r USING (version_id)
                          WHERE h.inviter=%s AND h.month_start=%s ORDER BY h.version_id,r.invitee""",
                   scope)


def seen_payments(db, scope):
    return execute(db, "SELECT COUNT(*) FROM paid_event WHERE inviter=%s", (scope[0],))[0][0]


def expect_busy(cfg, scope, bounds, expected):
    try:
        publish_current(cfg, scope, bounds, expected_version=expected)
    except pymysql.err.OperationalError as error:
        assert error.args[0] == 3572, error
    else:
        raise AssertionError("two publishers acquired the same head")


def expect_changed(cfg, scope, bounds, expected):
    try:
        publish_current(cfg, scope, bounds, expected_version=expected)
    except VersionChanged:
        return
    raise AssertionError("a superseded publication was accepted")


def check_publication(cfg, month, bounds):
    control, guarded, other = (4, month), (5, month), (6, month)
    with (closing(pymysql.connect(**cfg)) as old,
          closing(pymysql.connect(**cfg)) as writer,
          closing(pymysql.connect(**cfg)) as worker):
        for scope, member in ((control, 41), (guarded, 51), (other, 61)):
            provision(writer, scope, member)
        assert execute(old, "SELECT @@transaction_isolation") == (("REPEATABLE-READ",),)

        # Negative control only: a previous plain SELECT fixed this transaction's read view.
        # Locking the latest head and adopting it as our expectation cannot refresh that view.
        with tx(old):
            assert seen_payments(old, control) == 0
            record_purchase(writer, control, 41, bounds)
            fresh = publish_current(cfg, control, bounds, expected_version=None)
            assert first_page(cfg, *control) == (fresh, 1, True, [(41, 99, 0, "SPENT")])
            rebased = head_locked(old, control)
            assert rebased == fresh and seen_payments(old, control) == 0
            wrong = _publish_locked(old, control, bounds, mysql_utc, expected_version=rebased)
        assert wrong > fresh
        assert first_page(cfg, *control) == (wrong, 1, False, [(41, 0, 0, "PENDING")])
        assert seen_payments(writer, control) == 1
        print("PASS control: reused RR sees current head but 0 payments, newer version SPENT -> PENDING")

        # Correct a previously regressed head with a new snapshot, preserving the old versions.
        execute(worker, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        with tx(worker):
            repaired = _publish_locked(worker, control, bounds, mysql_utc, expected_version=wrong)
            expect_busy(cfg, control, bounds, wrong)
            assert first_page(cfg, *control) == (wrong, 1, False, [(41, 0, 0, "PENDING")])
        assert first_page(cfg, *control) == (repaired, 1, True, [(41, 99, 0, "SPENT")])
        assert page(cfg, *control, wrong) == (1, False, [(41, 0, 0, "PENDING")])
        expect_changed(cfg, control, bounds, wrong)
        assert len(published_rows(writer, control)) == 3
        assert first_page(cfg, *control)[0] == repaired
        print("PASS repair: NOWAIT 3572, winner committed SPENT 99/0, old retry rejected, old page unchanged")

        original = publish_current(cfg, guarded, bounds, expected_version=None)
        before = (1, False, [(51, 0, 0, "PENDING")])
        after = (1, True, [(51, 99, 0, "SPENT")])
        assert first_page(cfg, *guarded) == (original, *before)
        with tx(old):
            assert seen_payments(old, guarded) == 0
            record_purchase(writer, guarded, 51, bounds)
            # Hold a real, uncommitted publication while the second publisher tries both scopes.
            execute(worker, "SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            worker.begin()
            try:
                draft = _publish_locked(worker, guarded, bounds, mysql_utc, expected_version=original)
                assert first_page(cfg, *guarded) == (original, *before)
                expect_busy(cfg, guarded, bounds, original)
                independent = publish_current(cfg, other, bounds, expected_version=None)
                assert first_page(cfg, *other) == (independent, 1, False, [(61, 0, 0, "PENDING")])
            finally:
                worker.rollback()
            assert published_rows(writer, guarded) == ((original, None, 0, 51, 0, 0, "PENDING"),)
            assert first_page(cfg, *guarded) == (original, *before)
            assert seen_payments(old, guarded) == 0
            # Still in the old caller's transaction. The public entry point owns a fresh connection.
            winner = publish_current(cfg, guarded, bounds, expected_version=original)
            assert winner != draft and first_page(cfg, *guarded) == (winner, *after)
            assert seen_payments(old, guarded) == 0
        print("PASS contention: NOWAIT 3572, other inviter published, rollback kept original, retry SPENT")
        assert first_page(cfg, *guarded, status="SPENT") == (winner, *after)
        assert page(cfg, *guarded, original) == before
        saved = published_rows(writer, guarded)
        assert len(saved) == 2 and saved[0][1] is not None and saved[1][1] is None
        # Both delayed duplicate work and an old first-publication request must stop.
        for expected in (original, None):
            expect_changed(cfg, guarded, bounds, expected)
            assert published_rows(writer, guarded) == saved
            assert first_page(cfg, *guarded) == (winner, *after)
        assert page(cfg, *guarded, original) == before
        print("PASS stale retry: prior ID and NULL rejected, 2 versions intact, pinned PENDING, current SPENT 99/0")
