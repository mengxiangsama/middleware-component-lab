"""Exercise real SQLite transactions and the live etcd JSON gateway on loopback."""
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event

from handover import Assignment, SCHEMA, freeze, pack, pending, resume


def verify(grant, revoke, put, record, change):
    live = "/packing/live/station-7"

    def matches(row, assigned):
        return bool(row and row.get("lease") == assigned.lease
                    and b64decode(row["value"]).decode() == assigned.value())

    def is_live(assigned):
        return matches(record(live), assigned)

    def publish(plan):
        target = plan.target
        return change(live, {"mod_revision": plan.old_revision},
                      {"request_put": put(live, target.value(), target.lease)},
                      owner_lease=plan.old_lease)

    def observe(owner):
        row = record(live)
        assert matches(row, owner)
        return row["mod_revision"]

    with TemporaryDirectory(prefix="packing-station-") as directory:
        path = Path(directory) / "station.db"

        def connect():
            return closing(sqlite3.connect(path, timeout=0, isolation_level=None,
                                           autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL))

        a = Assignment(1, "A", grant())
        b = Assignment(2, "B", grant())
        other = grant()
        assert change(live, None, {"request_put": put(live, a.value(), a.lease)})
        observed = observe(a)
        with connect() as db, connect() as control:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO station VALUES (7,?,?,?,'ACTIVE',NULL,NULL)", a)
            db.execute("CREATE TABLE unguarded (parcel TEXT PRIMARY KEY, worker TEXT NOT NULL)")

            def compete():
                try:
                    freeze(control, a, observed, b.worker, b.lease)
                except sqlite3.OperationalError as exc:
                    assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
                else:
                    raise AssertionError("the old write must hold the SQLite writer lock")

            assert pack(db, a, "P1", "O1", staged=compete) == "PACKED"
            # Keep the decision made by A while it was still the current owner.
            cached = a if is_live(a) else None
            assert cached is not None
            assert freeze(control, a, observed, b.worker, b.lease)
            assert not freeze(control, a, observed, "C", other)
            assert is_live(a) and pack(db, a, "P2", "O2") == "FENCED"
            assert pack(db, b, "P2", "O2") == "FENCED"
            assert pack(db, None, "P1", "O1") == "FENCED"
            print("P1 committed first; freeze got SQLITE_BUSY, retry paused both workers")

        # Reopen after the pause. Lose the controller's reply after etcd accepts the Txn.
        def lost_reply(plan):
            assert publish(plan)
            raise TimeoutError("injected after Txn success")

        with connect() as db:
            assert pending(db).target == b
            try:
                resume(db, is_live, lost_reply)
            except TimeoutError as error:
                assert str(error) == "injected after Txn success"
            else:
                raise AssertionError("expected a lost reply")
            revoke(a.lease)
            b_revision = observe(b)
            assert pack(db, b, "P2", "O2") == "FENCED"

        # Let one controller read B, then pause it while the other moves to generation 3.
        observed_b, proceed = Event(), Event()

        def delayed_controller():
            def delayed_read(assigned):
                assert assigned == b and is_live(b)
                observed_b.set()
                assert proceed.wait(timeout=5)
                return True

            with connect() as delayed:
                return resume(delayed, delayed_read, publish)

        def fail_after_insert():
            raise InterruptedError("injected before commit")

        with connect() as db, connect() as control, ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(delayed_controller)
            try:
                assert observed_b.wait(timeout=5)
                assert resume(control, is_live, publish) == "ACTIVATED"
                assert observe(b) == b_revision and resume(control, is_live, publish) == "NO_PLAN"
                db.execute("INSERT INTO unguarded VALUES ('P2',?)", (cached.worker,))
                assert db.execute("SELECT * FROM unguarded").fetchall() == [("P2", "A")]
                assert pack(db, cached, "P2", "O2") == "FENCED"
                assert pack(db, b, "P1", "O1") == "REPLAY"
                for parcel, order in ((2, "O2"), ("P2", 42), ("", "O2"), ("P2", " ")):
                    try:
                        pack(db, b, parcel, order)
                    except ValueError:
                        pass
                    else:
                        raise AssertionError("invalid parcel or order ID")
                try:
                    pack(db, b, "P2", "O2", staged=fail_after_insert)
                except InterruptedError as error:
                    assert str(error) == "injected before commit"
                else:
                    raise AssertionError("expected rollback")
                assert not control.execute("SELECT 1 FROM packed WHERE parcel='P2'").fetchone()
                assert pack(db, b, "P2", "O2") == "PACKED"
                assert pack(db, b, "P2", "O2") == "REPLAY"
                assert pack(db, b, "P2", "changed") == "CONFLICT"
                print("lost reply recovered: unguarded P2=A; guarded A refused, P2=B once")
                next_a = Assignment(3, "A", grant())
                assert freeze(control, b, b_revision, next_a.worker, next_a.lease)
            finally:
                proceed.set()
            assert delayed.result(timeout=5) == "SUPERSEDED"
            assert pending(db).target == next_a
            assert resume(db, is_live, publish) == "ACTIVATED"
            assert is_live(next_a) and pack(db, a, "P3", "O3") == "FENCED"
            for wrong in (next_a._replace(generation=1), next_a._replace(worker="B"),
                          next_a._replace(lease=a.lease)):
                assert pack(db, wrong, "P3", "O3") == "FENCED"
            assert pack(db, next_a, "P3", "O3") == "PACKED"
            rows = db.execute("SELECT * FROM packed ORDER BY parcel").fetchall()
            assert rows == [("P1", "O1", 1, "A"), ("P2", "O2", 2, "B"), ("P3", "O3", 3, "A")]
            print("late activation refused; assignments P1=A/1 P2=B/2 P3=A/3")

            # A competing edit changes the revision. No automatic adoption of the new condition.
            c = Assignment(4, "C", grant())
            previous = record(live)
            assert freeze(control, next_a, observe(next_a), c.worker, c.lease)
            assert change(live, previous, {"request_put": put(live, next_a.value(), next_a.lease)},
                          owner_lease=next_a.lease)
            assert resume(db, is_live, publish) == "PAUSED" and is_live(next_a)
            assert change(live, record(live), {"request_put": put(live, c.value(), other)},
                          owner_lease=next_a.lease)
            assert resume(db, is_live, publish) == "PAUSED"
            revoke(other)
            assert not record(live) and resume(db, is_live, publish) == "PAUSED"
            for stale in (next_a, c):
                assert pack(db, stale, "P4", "O4") == "FENCED"
            assert db.execute("SELECT * FROM packed ORDER BY parcel").fetchall() == rows
            print("changed revision, wrong lease, missing key: PAUSED; P4 absent")
            print("SQLite", sqlite3.sqlite_version)
    assert not path.parent.exists()
    print("removed", path.parent.name)
