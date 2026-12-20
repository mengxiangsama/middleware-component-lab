"""Run the account collision, missing mapping, correction and release replay on disk."""
from datetime import timedelta
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from accounts import bind_accounts, enable_accounts
from load import HERE, Manifest, load_batch, report
from publication import publish, read_release
from snapshots import load_signups
from verify import export
from verify_calendar import dec, reject
from verify_publication import absent
from verify_snapshots import nov, registration


LINKS = [("app", "007", "007"), ("app", "7", "7"),
         ("web", "007", "M"), ("web", "w", "007")]
APP, WEB = ["007", "007", "7"], ["007", "w"]
DAY, TODAY = dec(7), dec(12)
WINDOW = (nov(7), nov(8), TODAY, 30)
SIGNUPS = [(member, nov(7)) for member in ("007", "7", "M")]


def local_file(db, folder, edition, origin, accounts):
    path = folder / f"accounts-{len(list(folder.glob('accounts-*.parquet')))}.parquet"
    db.execute("""CREATE OR REPLACE TEMP TABLE raw_accounts
                  (edition INTEGER, visit_day DATE, origin VARCHAR, local_id VARCHAR)""")
    if accounts:
        db.executemany("INSERT INTO raw_accounts VALUES (?,?,?,?)",
                       [(edition, DAY, origin, k) for k in accounts])
    db.execute("COPY raw_accounts TO ? (FORMAT PARQUET)", [str(path)])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return Manifest(edition, DAY, origin, len(accounts), digest, DAY + timedelta(days=1)), path


def setup(db):
    for file in ("schema.sql", "publication.sql"):
        db.execute((HERE / file).read_text(encoding="utf-8"))
    db.executemany("INSERT INTO signup VALUES (?,?)", SIGNUPS)


def control(folder):
    # Deliberate misuse of the old contract: pretend the local numbers are member IDs.
    with duckdb.connect() as db:
        setup(db)
        for origin, ids in [("app", APP), ("web", WEB)]:
            batch = export(db, folder, DAY, origin, ids)
            assert load_batch(db, *batch, received_on=TODAY) == "LOADED"
        assert report(db, 1, *WINDOW)[0][4:] == (3, 2, 66.67)
        reject(lambda: load_batch(db, *batch, received_on=TODAY, map_id="v1"), "wrong account map")
        reject(lambda: enable_accounts(db), "enable account mapping before visits or releases")
    print("PASS unscoped local numbers counted 2/3; mixed-mode replay refused")


def verify(folder):
    control(folder)
    path = str(folder / "mapped.duckdb")
    with duckdb.connect(path) as db, duckdb.connect(path) as reader:
        setup(db)
        enable_accounts(db)
        assert load_signups(db, *registration(db, folder, 20, SIGNUPS), received_on=TODAY) == "LOADED"

        def bind(links, edition=1, key="v1", received=dec(10)):
            return bind_accounts(db, edition, key, links, received_on=received)

        def send(batch, key="v1", received=TODAY):
            return load_batch(db, *batch, received_on=received, map_id=key)

        for bad in [LINKS + [LINKS[0]], LINKS[:-1] + [("web", "007", "7")]]:
            reject(lambda: bind(bad), "duplicate local account")
        for bad in [("web", 7, "M"), ("web", " ", "M"), ("app", "7", None)]:
            reject(lambda: bind([bad]), "invalid account link")
        app = local_file(db, folder, 1, "app", APP)
        reject(lambda: send(app), "account snapshot unavailable")
        assert bind(LINKS) == "BOUND"
        assert bind(reversed(LINKS), received=TODAY) == "REPLAY"
        assert db.execute("SELECT received_on FROM account_snapshot").fetchall() == [(dec(10),)]
        corrected = [*LINKS[:2], ("web", "007", "7"), LINKS[3]]
        for args in [(corrected,), (LINKS, 1, "v2"), (LINKS, 2, "v1")]:
            reject(lambda: bind(*args), "conflicting account snapshot")
        reject(lambda: send(app, received=dec(9)), "account snapshot unavailable")
        reject(lambda: publish(db, "early", 1, nov(7), nov(8), dec(9)), "account snapshot unavailable")
        absent(reader, "early")
        reject(lambda: send(export(db, folder, DAY, "app", APP)), "wrong columns")
        assert send(app) == "LOADED" and send(app) == "REPLAY"
        for wrong in (None, "v2"):
            reject(lambda: send(app, wrong), "wrong account map")
        print("PASS duplicate/ambiguous links and wrong mode blocked; future map not used")

        for wrong in ["7", None, ""]:
            # 7 exists in the App namespace only. The valid w row must also roll back.
            bad = local_file(db, folder, 1, "web", ["w", wrong])
            reject(lambda: send(bad), "unmapped account")
            for table in ("visits", "receipt"):
                assert reader.execute(f"SELECT count(*) FROM {table} WHERE origin='web'").fetchone() == (0,)
        morning = publish(db, "morning", 1, *WINDOW, signup_version=20)
        assert morning.cells[0][2:] == ("MISSING_WEB", 3, None, None, None)
        assert len(morning.inputs) == 1
        print("PASS missing web mapping: 0 web receipts, 0 web visits, MISSING_WEB, no denominator")

        web = local_file(db, folder, 1, "web", WEB)
        assert send(web) == "LOADED"
        assert reader.execute("""
            SELECT member_id, count(*) FROM visits WHERE edition=1 GROUP BY 1 ORDER BY 1
        """).fetchall() == [("007", 3), ("7", 1), ("M", 1)]
        full = publish(db, "full", 1, *WINDOW, signup_version=20)
        assert full.cells[0][2:] == ("READY", 3, 3, 3, 100.0)
        assert [row[2] for row in full.inputs] == [3, 2]
        assert publish(db, "morning", 1, *WINDOW, signup_version=20) == morning
        assert bind(corrected, 2, "v2", TODAY) == "BOUND"
        for origin, ids in [("app", APP), ("web", WEB)]:
            batch = local_file(db, folder, 2, origin, ids)
            assert send(batch, "v2") == "LOADED"
        reject(lambda: publish(db, "full", 2, *WINDOW, signup_version=20),
               "release id already used for different parameters")
        revised = publish(db, "revised", 2, *WINDOW, signup_version=20)
        assert revised.cells[0][2:] == ("READY", 3, 3, 2, 66.67)
        assert report(reader, 2, *WINDOW) == revised.cells
        assert reader.execute("""
            SELECT member_id, count(*) FROM visits WHERE edition=2 GROUP BY 1 ORDER BY 1
        """).fetchall() == [("007", 3), ("7", 2)]
        assert bind([], 3, "empty") == "BOUND"
        for origin in ("app", "web"):
            assert send(local_file(db, folder, 3, origin, []), "empty") == "LOADED"
        assert publish(db, "zero", 3, *WINDOW).cells[0][2:] == ("READY", 3, 3, 0, 0.0)
        print("PASS 5 visits -> 007 x3, 7 x1, M x1; v1=3/3, v2=2/3, sealed empty=0/3")

    with duckdb.connect(path) as db:
        assert read_release(db, "morning") == morning
        assert read_release(db, "full") == full
        assert publish(db, "revised", 2, *WINDOW, signup_version=20) == revised
        assert db.execute("""
            SELECT release_id, edition, map_id, signup_version, retained
            FROM publication JOIN account_snapshot USING (edition)
            JOIN published_cell USING (release_id) WHERE status='TOTAL' ORDER BY release_id
        """).fetchall() == [("full", 1, "v1", 20, 3), ("morning", 1, "v1", 20, None),
                            ("revised", 2, "v2", 20, 2), ("zero", 3, "empty", None, 0)]
        print("PASS reopened releases: morning pending, full v1=3, revised v2=2, zero=0")

        # Simulate accidental loss outside the append-only importer, after publication.
        db.execute("DELETE FROM account_link WHERE edition=2 AND origin='web' AND local_id='007'")
        reject(lambda: publish(db, "lost", 2, *WINDOW, signup_version=20),
               "account snapshot unavailable")
        absent(db, "lost")
        assert read_release(db, "revised") == revised
        print("PASS v2 missing a link: fresh release blocked, saved report unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory(prefix="retention-accounts-") as folder:
        verify(Path(folder))
