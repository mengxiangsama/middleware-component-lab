"""Check the approved round, not just row counts or SQLite file integrity."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory

from award import initialize
from settlement import HISTORY_GUARDS, approve, prepare, publish, score, seal, setup, write
from upgrade_guards import install, schema
from verify import interrupt, isolated_server
from verify_award import BASE, FIXED, TIED, members, rejected
from verify_settlement import FINAL, blocked, feed, ledger


SECOND = replace(BASE, period=2, mode="fixed", budget=5)
ROUNDS = ((BASE, "review7", TIED), (SECOND, "review8", FIXED))
COLLISION = "existing approval or request"
IMPORT = """INSERT OR REPLACE INTO decision
            SELECT tenant,activity,? AS target_period,? AS target_request,'import',approved
            FROM decision WHERE tenant=7 AND activity=21 AND period=1"""


def remove_guards_for_test(path):
    """In a disposable fixture only, reproduce the schema before the three extra guards."""
    with write(path) as db:
        for name in HISTORY_GUARDS:
            db.execute(f"DROP TRIGGER {name}")


def seed(path, cmd):
    archive = []
    for rule, request, _ in ROUNDS:
        with write(path) as db:
            feed(db, rule.scope)
            seal(db, rule, FINAL)
        reviewed = prepare(path, cmd, rule.scope)
        # Synthetic external record from the review step, not copied back out of decision.
        archive.append((*rule.scope, request, "ops1", reviewed.payload()))
        assert approve(path, reviewed, request, "ops1") == "approved"
    assert ledger(path) == (16, 2, 2, 0, 0)
    return archive


def history(path):
    with closing(sqlite3.connect(path)) as db:
        return tuple(db.execute(f"SELECT * FROM {table} ORDER BY 1,2,3,4").fetchall()
                     for table in ("score_event", "sealed", "decision"))


def old_behavior(path, cmd):
    setup(path)
    archive = seed(path, cmd)
    remove_guards_for_test(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA recursive_triggers=OFF")
        db.execute(IMPORT, (1, "review8"))
        assert db.execute("SELECT period,request,reviewer FROM decision").fetchall() == [
            (1, "review8", "import")]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    with rejected(path, "decision archive mismatch"):
        install(path, archive=archive)
    with closing(sqlite3.connect(path)) as db:
        assert not any(("trigger", name) in schema(db) for name in HISTORY_GUARDS)
    print("PASS damaged legacy copy: archive mismatch, no guards installed")
    with rejected(path, "history upgrade required"):
        publish(path, cmd, BASE.scope, "review8")
    assert ledger(path) == (16, 2, 1, 0, 0)
    print("CONTROL decisions 2 -> 1 despite integrity ok; guarded publisher refused misbound review8")


def reject_import(path, period, request, *, recursive=0):
    before = history(path)
    with blocked(COLLISION), write(path) as db:
        db.execute("PRAGMA recursive_triggers=" + str(recursive))
        db.execute(IMPORT, (period, request))
    assert history(path) == before


def protected(path, cmd, migrate):
    setup(path)
    archive = seed(path, cmd)
    original = history(path)
    if migrate:
        remove_guards_for_test(path)
        with rejected(path, "history upgrade required"), write(path):
            raise AssertionError("unprotected write")
        with rejected(path, "history upgrade required"):
            publish(path, cmd, BASE.scope, "review7")
        with closing(sqlite3.connect(path)) as busy:
            busy.execute("BEGIN IMMEDIATE")
            try:
                install(path, archive=archive, timeout=0)
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
            else:
                raise AssertionError("expected another writer")
        changed = (*archive[0][:4], "different-reviewer", archive[0][5])
        for wrong in (archive[:1], archive + archive[:1], [changed, archive[1]]):
            with rejected(path, "decision archive mismatch"):
                install(path, archive=wrong)
        assert install(path, archive=archive) == "installed"
    assert install(path, archive=archive) == "already protected"
    assert history(path) == original

    # An open period for importing scores. A collision in statement two must undo statement one.
    third = replace(BASE, period=3)
    with write(path) as db:
        assert score(db, third.scope, 1, 31, 150) == "recorded"
    before = history(path)
    with blocked("existing score sequence"), write(path) as db:
        db.execute("PRAGMA recursive_triggers=OFF")
        score(db, third.scope, 2, 22, 140)
        db.execute("REPLACE INTO score_event VALUES(7,21,3,1,'31',999)")
    assert history(path) == before
    with write(path) as db:
        assert score(db, third.scope, 1, 31, 150) == "replay"
        one = replace(third, expected=1)
        seal(db, one, 1)
    with blocked("existing closure"), write(path) as db:
        db.execute("PRAGMA recursive_triggers=OFF")
        db.execute("""REPLACE INTO sealed SELECT tenant,activity,period,rule,7,scores
                      FROM sealed WHERE tenant=7 AND activity=21 AND period=1""")

    reject_import(path, 1, "other")    # period key only
    reject_import(path, 3, "review7")  # tenant/request only, period 3 has no decision
    reject_import(path, 1, "review8")  # period and request identify different rows
    reject_import(path, 1, "review8", recursive=1)
    assert all(now[:len(old)] == old for now, old in zip(history(path), original))
    assert ledger(path) == (17, 3, 2, 0, 0)
    for rule, request, expected in ROUNDS:
        with write(path) as db:
            assert seal(db, rule, FINAL) == "replay"
        assert approve(path, prepare(path, cmd, rule.scope), request, "ops1") == "replay"
        assert cmd("DEL", rule.key) == 1
        saved = publish(path, cmd, rule.scope, request)
        assert members(saved[1]) == expected
        assert cmd("DEL", rule.key) == 1
        assert publish(path, cmd, rule.scope, request) == saved
    assert ledger(path) == (17, 3, 2, 2, 11)
    with rejected(path, "approval required"):
        publish(path, cmd, BASE.scope, "review8")

    other = replace(BASE, tenant=8)
    with write(path) as db:
        feed(db, other.scope)
        seal(db, other, FINAL)
    assert approve(path, prepare(path, cmd, other.scope), "review7", "ops2") == "approved"
    print("PASS", "upgraded" if migrate else "fresh",
          "score batch rolled back; closure and both approval keys preserved; cross-tenant reuse allowed")
    print("PASS cache loss: review7 -> 6, review8 -> 5; deleted-cache replay still 2 releases / 11 seats")


def unrelated(root):
    path = root / "eligibility-only.sqlite"
    initialize(path)
    with rejected(path, "unrecognized settlement schema"):
        install(path, archive=[])
    with closing(sqlite3.connect(path)) as db:
        assert not any(key[0] == "trigger" for key in schema(db))
    invalid = root / "incompatible.sqlite"
    setup(invalid)
    remove_guards_for_test(invalid)
    with closing(sqlite3.connect(invalid, isolation_level=None)) as db:
        db.execute("CREATE TRIGGER keep_decision BEFORE INSERT ON decision BEGIN SELECT 1; END")
    with rejected(invalid, "unrecognized settlement schema"):
        install(invalid, archive=[])
    print("PASS eligibility-only database and incompatible trigger refused")


def verify(server, cli):
    with TemporaryDirectory(prefix="award-import-") as tmp, isolated_server(server, cli) as cmd:
        root = Path(tmp)
        print("SQLite", sqlite3.sqlite_version)
        old_behavior(root / "old.sqlite", cmd)
        protected(root / "new.sqlite", cmd, False)
        protected(root / "upgrade.sqlite", cmd, True)
        unrelated(root)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("run without -O: verify_history.py server cli")
    signal.signal(signal.SIGTERM, interrupt)
    verify(*sys.argv[1:])
