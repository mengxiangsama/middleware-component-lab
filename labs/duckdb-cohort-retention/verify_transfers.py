"""Day-end and event-time attribution against actual Parquet deliveries and DuckDB."""
import calendar
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import duckdb

from accounts import bind_accounts, enable_accounts
from history import day_bounds
from load import HERE, Manifest, load_batch
from publication import publish, read_release
from snapshots import load_signups
from verify_accounts import DAY, TODAY, WINDOW, local_file
from verify_calendar import dec, reject
from verify_publication import absent
from verify_snapshots import nov, registration

# 2026-12-07 00:00 in Shanghai, independently expressed as UTC. No floats.
START = calendar.timegm((2026, 12, 6, 16, 0, 0)) * 1_000_000
NOON = START + 43_200_000_000
END = START + 86_400_000_000
MEMBERS = [("A", nov(7)), ("B", nov(7)), ("X", nov(8))]
APP = [("007", NOON - 1), ("007", NOON), ("7", START)]
WEB = [("007", END - 1)]


def history(transfer=NOON):
    return [("app", "007", "A", START, transfer),
            ("app", "007", "B", transfer, END),
            ("app", "7", "B", START, NOON),
            ("app", "7", "X", NOON, END),
            ("web", "007", "B", START, END)]


def setup(db, folder, *, timed):
    for name in ("schema.sql", "publication.sql"):
        db.execute((HERE / name).read_text(encoding="utf-8"))
    enable_accounts(db, timed=timed)
    snapshot = registration(db, folder, 20, MEMBERS)
    assert load_signups(db, *snapshot, received_on=TODAY) == "LOADED"


def delivery(db, folder, edition, origin, rows):
    path = folder / f"timed-{len(list(folder.glob('timed-*.parquet')))}.parquet"
    db.execute("""CREATE OR REPLACE TEMP TABLE raw_visits(
        edition INTEGER, visit_day DATE, origin VARCHAR, local_id VARCHAR, occurred_us BIGINT)""")
    if rows:
        db.executemany("INSERT INTO raw_visits VALUES (?,?,?,?,?)",
                       [(edition, DAY, origin, *row) for row in rows])
    db.execute("COPY raw_visits TO ? (FORMAT PARQUET)", [str(path)])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return Manifest(edition, DAY, origin, len(rows), digest, dec(8)), path


def counts(db, edition):
    return db.execute("""
        SELECT member_id, count(*) FROM visits WHERE edition=? GROUP BY 1 ORDER BY 1
    """, [edition]).fetchall()


def no_app(reader, edition):
    for table in ("visits", "receipt"):
        assert reader.execute(f"SELECT count(*) FROM {table} WHERE edition=? AND origin='app'",
                              [edition]).fetchone() == (0,)


def control(folder):
    # Deliberate contract violation: collapse the whole day to the final owners.
    with duckdb.connect() as db:
        setup(db, folder, timed=False)
        links = [("app", "007", "B"), ("app", "7", "X"), ("web", "007", "B")]
        bind_accounts(db, 1, "end", (iter(row) for row in links), received_on=dec(10))
        batch = delivery(db, folder, 1, "app", APP)
        reject(lambda: load_batch(db, *batch, received_on=TODAY, map_id="end"), "wrong columns")
        for origin, rows in [("app", APP), ("web", WEB)]:
            old = local_file(db, folder, 1, origin, [k for k, _ in rows])
            assert load_batch(db, *old, received_on=TODAY, map_id="end") == "LOADED"
        result = publish(db, "day-end", 1, *WINDOW, signup_version=20)
        assert counts(db, 1) == [("B", 3), ("X", 1)]
        assert result.cells[0][2:] == ("READY", 2, 2, 1, 50.0)
        print("CONTROL day-end: 4 visits, 2 distinct (B,X), D30=1/2")


def verify(folder):
    assert duckdb.__version__ == "1.4.4"
    assert day_bounds(DAY) == (START, END)
    control(folder)
    path = str(folder / "history.duckdb")
    with duckdb.connect(path) as db, duckdb.connect(path) as reader:
        setup(db, folder, timed=True)

        def bind(spans, edition=1, key="map1"):
            return bind_accounts(db, edition, key, spans, received_on=dec(10))

        def send(batch, key="map1", received=TODAY):
            return load_batch(db, *batch, received_on=received, map_id=key)

        for lo, hi in [(START, START), (END, START), (False, NOON), (1.0, NOON), (START, 2**63)]:
            reject(lambda: bind([("app", "007", "A", lo, hi)]), "invalid account span")
        reject(lambda: bind([("web", "007", "A")]), "invalid account link")
        for extra in [history()[0], ("app", "007", "X", NOON - 1, NOON + 1)]:
            reject(lambda: bind(history() + [extra]), "overlapping account spans")
        assert reader.execute("SELECT count(*) FROM account_snapshot").fetchone() == (0,)
        assert bind(history()) == "BOUND"
        assert bind((iter(row) for row in reversed(history()))) == "REPLAY"
        reject(lambda: bind(history(NOON - 1)), "conflicting account snapshot")
        reject(lambda: bind(history(), 2), "conflicting account snapshot")
        reject(lambda: publish(db, "early", 1, nov(7), nov(8), dec(9)), "account snapshot unavailable")
        absent(reader, "early")

        web = delivery(db, folder, 1, "web", WEB)
        assert send(web) == "LOADED"
        reject(lambda: send(local_file(db, folder, 1, "app", ["007"])), "wrong columns")
        for instant in [None, START - 1, END, START // 1000]:
            bad = delivery(db, folder, 1, "app", [APP[0], ("007", instant)])
            reject(lambda: send(bad), "visit outside business day")
            no_app(reader, 1)
        for local in [None, "unknown"]:
            bad = delivery(db, folder, 1, "app", [APP[0], (local, NOON)])
            reject(lambda: send(bad), "visit needs exactly one owner")
            no_app(reader, 1)
        pending = publish(db, "pending", 1, *WINDOW, signup_version=20)
        assert pending.cells[0][2:] == ("MISSING_APP", 2, None, None, None)
        assert len(pending.inputs) == 1 and pending.inputs[0][1] == "web"
        print("PASS invalid day/unit or unknown account: app receipts=0 visits=0 MISSING_APP")

        app = delivery(db, folder, 1, "app", APP)
        assert send(app) == "LOADED" and send(app) == "REPLAY"
        reject(lambda: send(app, "map2"), "wrong account map")
        reject(lambda: send(app, received=dec(9)), "account snapshot unavailable")
        reject(lambda: send(delivery(db, folder, 1, "app", APP[:-1])), "conflicting delivery")
        assert reader.execute("""
            SELECT origin, local_id, occurred_us, start_us, member_id
            FROM visits WHERE edition=1 ORDER BY occurred_us
        """).fetchall() == [("app", "7", START, START, "B"),
                            ("app", "007", NOON - 1, START, "A"),
                            ("app", "007", NOON, NOON, "B"),
                            ("web", "007", END - 1, START, "B")]
        assert counts(reader, 1) == [("A", 1), ("B", 3)]
        first = publish(db, "first", 1, *WINDOW, signup_version=20)
        assert first.cells[0][2:] == ("READY", 2, 2, 2, 100.0)
        assert [row[2] for row in first.inputs] == [3, 1]
        print("PASS app 007 noon-1us=A noon=B; 4 visits, 2 distinct (A,B), D30=2/2")

        assert bind(history(NOON - 1), 2, "map2") == "BOUND"
        for origin, rows in [("app", APP), ("web", WEB)]:
            assert send(delivery(db, folder, 2, origin, rows), "map2") == "LOADED"
        reject(lambda: publish(db, "first", 2, *WINDOW, signup_version=20),
               "release id already used for different parameters")
        revised = publish(db, "revised", 2, *WINDOW, signup_version=20)
        assert counts(reader, 2) == [("B", 4)]
        assert revised.cells[0][2:] == ("READY", 2, 2, 1, 50.0)

        # Identical visits are two input rows, but one retained member.
        assert bind(history(), 3, "repeat") == "BOUND"
        assert send(delivery(db, folder, 3, "app", [APP[0]] * 2), "repeat") == "LOADED"
        assert send(delivery(db, folder, 3, "web", []), "repeat") == "LOADED"
        assert counts(reader, 3) == [("A", 2)]
        assert publish(db, "repeat", 3, *WINDOW, signup_version=20).cells[0][5] == 1
        print("PASS duplicate visits preserved; sealed empty web, 2 rows for A, D30=1/2")

        # Leave app 7 unbound for one microsecond. A last-start-only lookup
        # would still pick the old owner in a gap after its end.
        gap = history()
        gap[2] = ("app", "7", "B", START, NOON - 1)
        assert bind(gap, 4, "gap") == "BOUND"
        batch = delivery(db, folder, 4, "app", [APP[1], ("7", NOON - 1)])
        reject(lambda: send(batch, "gap"), "visit needs exactly one owner")
        no_app(reader, 4)
        # Simulate an out-of-contract edit in this disposable test database.
        # One double match and one gap now cancel in the inner join row count.
        db.execute("""UPDATE account_span SET end_us=end_us+1
                      WHERE edition=4 AND origin='app' AND local_id='007' AND member_id='A'""")
        assert db.execute("""
            SELECT count(*) FROM read_parquet(?) v JOIN account_span s
              USING (edition, origin, local_id)
            WHERE v.occurred_us >= s.start_us AND v.occurred_us < s.end_us
        """, [str(batch[1])]).fetchone() == (2,)
        reject(lambda: send(batch, "gap"), "visit needs exactly one owner")
        no_app(reader, 4)
        overlap = delivery(db, folder, 4, "app", [APP[1]])
        reject(lambda: send(overlap, "gap"), "visit needs exactly one owner")
        no_app(reader, 4)
        print("PASS two inputs, two inner matches, one overlap + one gap: entire file rolled back")

        assert bind(history(), 5, "recover") == "BOUND"
        assert send(delivery(db, folder, 5, "web", WEB), "recover") == "LOADED"
        interrupted = delivery(db, folder, 5, "app", APP)

    with duckdb.connect(path) as db:
        assert read_release(db, "pending") == pending
        assert read_release(db, "first") == first
        assert publish(db, "revised", 2, *WINDOW, signup_version=20) == revised
        assert load_batch(db, *app, received_on=TODAY, map_id="map1") == "REPLAY"
        assert counts(db, 1) == [("A", 1), ("B", 3)]
        print("PASS reopened: pending=MISSING_APP, first=2/2, revised=1/2; replay stable")

    # No open connection in the parent while the writer owns the database.
    manifest, file = interrupted
    for phase, code in [("before", 41), ("after", 42)]:
        child = subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys; from verify_transfers import stop_writer; stop_writer(*sys.argv[1:])",
             path, str(file), manifest.digest, phase],
            cwd=HERE, env={**os.environ, "TMPDIR": str(folder)}, timeout=30, check=False)
        assert child.returncode == code
        with duckdb.connect(path) as db:
            if phase == "before":
                no_app(db, 5)
                assert counts(db, 5) == [("B", 1)]
            else:
                assert load_batch(db, manifest, file, received_on=TODAY, map_id="recover") == "REPLAY"
                assert counts(db, 5) == [("A", 1), ("B", 3)]
                assert publish(db, "recover", 5, *WINDOW, signup_version=20).cells == first.cells
    print("PASS exit before commit: no app receipt or visits; after commit: REPLAY, 4 visits, D30=2/2")


def stop_writer(path, file, digest, phase):
    import load

    db = duckdb.connect(path)
    manifest = Manifest(5, DAY, "app", len(APP), digest, dec(8))
    if phase == "before":
        insert = load.insert_at_visit

        def stop_after_insert(conn, day):
            insert(conn, day)
            os._exit(41)

        load.insert_at_visit = stop_after_insert
    assert load_batch(db, manifest, file, received_on=TODAY, map_id="recover") == "LOADED"
    # Simulate losing the successful reply before the parent sees it.
    os._exit(42)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory(prefix="retention-transfers-") as folder:
        verify(Path(folder))
