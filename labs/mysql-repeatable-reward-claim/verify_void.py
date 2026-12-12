"""Voided round identity and the boundary of one InnoDB transaction."""
from contextlib import closing
from pathlib import Path
import signal
import sys

import pymysql

from verify import execute as sql, interrupt, main, tx


def claim(db, member, task, reward, round_no, request, *, fail=False):
    """Lab: one reward per round, terminal VOID does not auto-replace a claim."""
    scope = (member, task)
    key = (*scope, reward, round_no)
    with tx(db):
        progress = sql(db, """SELECT accrued,next_round FROM progress
                              WHERE member_id=%s AND task_run_id=%s FOR UPDATE""", scope)
        if not progress or reward != 3:
            return "UNKNOWN"
        previous = sql(db, """SELECT reward_id,round_no FROM task_reward_claim
                             WHERE member_id=%s AND task_run_id=%s AND request_id=%s FOR UPDATE""",
                       (*scope, request))
        if previous and previous != ((reward, round_no),):
            return "KEY_CONFLICT"
        # Exact claim identity; do not filter by status to decide whether it exists.
        stored = sql(db, """SELECT status,request_id FROM task_reward_claim
                           WHERE member_id=%s AND task_run_id=%s AND reward_id=%s AND round_no=%s
                           FOR UPDATE""", key)
        if stored:
            status, owner_request = stored[0]
            if status == 0:
                return "VOID"
            return "REPLAY" if owner_request == request else "ALREADY_CLAIMED"
        accrued, next_round = progress[0]
        if next_round != round_no:
            return "STALE_ROUND"
        if accrued < round_no * 10:
            return "NOT_READY"
        sql(db, "INSERT INTO task_reward_claim VALUES (%s,%s,%s,%s,1,%s)", (*key, request))
        sql(db, "INSERT INTO grant_ledger VALUES (%s,%s,%s,%s,5)", key)
        if fail:
            raise RuntimeError("fixture abort after grant")
        sql(db, """UPDATE progress SET next_round=next_round+1
                   WHERE member_id=%s AND task_run_id=%s""", scope)
        return "GRANTED"


def exercise(cfg, _data):
    with closing(pymysql.connect(**cfg)) as admin:
        assert sql(admin, "SELECT VERSION()") == (("8.0.46",),)
        assert sql(admin, "SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0][1]
        sql(admin, "CREATE DATABASE reward_void")
    cfg = dict(cfg, database="reward_void")
    with closing(pymysql.connect(**cfg)) as caller, closing(pymysql.connect(**cfg)) as other:
        for ddl in (
            """CREATE TABLE progress (
                member_id BIGINT NOT NULL, task_run_id BIGINT NOT NULL,
                accrued INT NOT NULL, next_round INT NOT NULL, PRIMARY KEY(member_id,task_run_id)
            ) ENGINE=InnoDB""",
            """CREATE TABLE task_reward_claim (
                member_id BIGINT NOT NULL, task_run_id BIGINT NOT NULL, reward_id INT NOT NULL,
                round_no INT NOT NULL, status TINYINT NOT NULL, request_id VARBINARY(64) NOT NULL,
                PRIMARY KEY(member_id,task_run_id,reward_id,round_no),
                UNIQUE KEY request_key(member_id,task_run_id,request_id), CHECK(status IN (0,1))
            ) ENGINE=InnoDB""",
            """CREATE TABLE grant_ledger (
                member_id BIGINT NOT NULL, task_run_id BIGINT NOT NULL, reward_id INT NOT NULL,
                round_no INT NOT NULL, units INT NOT NULL,
                PRIMARY KEY(member_id,task_run_id,reward_id,round_no),
                FOREIGN KEY(member_id,task_run_id,reward_id,round_no)
                REFERENCES task_reward_claim(member_id,task_run_id,reward_id,round_no)
            ) ENGINE=InnoDB""",
            """CREATE TABLE independent_credit_fixture (
                request_id VARBINARY(64) PRIMARY KEY, units INT NOT NULL
            ) ENGINE=InnoDB""",
        ):
            sql(caller, ddl)
        sql(caller, "INSERT INTO progress VALUES (7,42,110,2),(8,42,110,1)")
        sql(caller, """INSERT INTO task_reward_claim VALUES
                       (7,42,3,1,0,'original-void'),(8,42,3,1,0,'blocked-by-policy')""")
        sql(caller, "INSERT INTO grant_ledger VALUES (7,42,3,1,5)")
        scope = (7,42,3,1)
        # Negative control: active-only precheck sees no claim, but the exact key is occupied.
        caller.begin()
        try:
            assert not sql(caller, """SELECT 1 FROM task_reward_claim
                                     WHERE member_id=%s AND task_run_id=%s AND reward_id=%s
                                       AND round_no=%s AND status=1""", scope)
            # Independent MySQL connection commits a synthetic credit before the local insert.
            # It is a transaction-boundary model, not an actual external service.
            with tx(other):
                sql(other, "INSERT INTO independent_credit_fixture VALUES ('wrong-new-request',5)")
            try:
                sql(caller, "INSERT INTO task_reward_claim VALUES (%s,%s,%s,%s,1,'wrong-new-request')", scope)
            except pymysql.err.IntegrityError as error:
                assert error.args[0] == 1062, error
            else:
                raise AssertionError("voided key incorrectly accepted")
        finally:
            caller.rollback()
        assert sql(other, "SELECT units FROM independent_credit_fixture") == ((5,),)
        print("active-only sees no row; insert hits 1062; separately committed synthetic credit survives rollback")

        baseline = sql(other, "SELECT * FROM grant_ledger")
        assert claim(caller, *scope, b"original-void") == "VOID"
        assert claim(caller, *scope, b"retry-new-key") == "VOID"
        assert claim(caller, *scope, b"retry-new-key") == "VOID"
        assert claim(caller, 7, 42, 3, 2, b"original-void") == "KEY_CONFLICT"
        assert claim(caller, 8, 42, 3, 1, b"new") == "VOID"
        assert claim(caller, 8, 42, 3, 2, b"new") == "STALE_ROUND"
        assert sql(other, "SELECT next_round FROM progress WHERE member_id=8") == ((1,),)
        assert sql(other, "SELECT * FROM grant_ledger") == baseline
        print("old/new keys for void round grant nothing; void does not advance a stuck round automatically")

        try:
            claim(caller, 7, 42, 3, 2, b"round-2", fail=True)
        except RuntimeError as error:
            assert str(error) == "fixture abort after grant"
        else:
            raise AssertionError("expected staged grant rolled back")
        assert sql(other, "SELECT * FROM grant_ledger") == baseline
        assert not sql(other, "SELECT 1 FROM task_reward_claim WHERE request_id='round-2'")
        assert claim(caller, 7, 42, 3, 2, b"round-2") == "GRANTED"
        assert claim(caller, 7, 42, 3, 2, b"round-2") == "REPLAY"
        assert claim(caller, 7, 42, 3, 2, b"different") == "ALREADY_CLAIMED"
        assert sql(other, """SELECT round_no,status,request_id FROM task_reward_claim
                            WHERE member_id=7 ORDER BY round_no""") == (
            (1,0,b"original-void"), (2,1,b"round-2"))
        assert sql(other, """SELECT round_no,units FROM grant_ledger
                            WHERE member_id=7 ORDER BY round_no""") == ((1,5),(2,5))
        assert sql(other, "SELECT next_round FROM progress WHERE member_id=7") == ((3,),)
        assert sql(other, "SELECT COUNT(*) FROM independent_credit_fixture") == ((1,),)
        print("new round 2: failure rolls back claim/grant; retry grants 5 once; prior void and ledger preserved")


if __name__ == "__main__":
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    main(*(Path(p).resolve() for p in sys.argv[1:]), exercise=exercise)
