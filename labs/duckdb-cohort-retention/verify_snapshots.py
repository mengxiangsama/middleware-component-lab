"""Replay D30 after the registration producer corrects two dates and replaces a cohort."""
from dataclasses import replace
from datetime import date
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import duckdb

from load import HERE, initialize_calendar, load_batch
from publication import publish, read_release
from snapshots import SignupManifest, load_signups
from verify import export
from verify_calendar import SPANS, dec, reject
from verify_publication import absent, between_cells_and_files


def nov(day):
    return date(2026, 11, day)


TODAY = dec(12)
PARAMS = (1, nov(7), nov(10), TODAY, 30)
V10 = [("007", nov(7)), ("7", nov(8))]
V11 = [("7", nov(7)), ("007", nov(8))]
V12 = [("007", nov(8)), ("K", nov(9)), ("N", nov(9))]


def registration(db, folder, version, rows):
    path = folder / f"members-{len(list(folder.glob('members-*.parquet')))}.parquet"
    db.execute("""CREATE OR REPLACE TEMP TABLE outgoing_signup(
                    signup_version INTEGER, member_id VARCHAR, signup_day DATE)""")
    if rows:
        db.executemany("INSERT INTO outgoing_signup VALUES (?,?,?)",
                       [(version, *row) for row in rows])
    db.execute("COPY outgoing_signup TO ? (FORMAT PARQUET)", [str(path)])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return SignupManifest(version, nov(7), nov(10), len(rows), digest, dec(11)), path


def ingest(db, pair, received=TODAY):
    return load_signups(db, *pair, received_on=received)


def invalid_inputs(db, folder):
    manifest, file = registration(db, folder, 20, V10)
    for changes, reason in [
        (dict(version=True), "invalid signup version"),
        (dict(version=21), "invalid signup members or coverage"),
        (dict(digest="0" * 64), "signup digest mismatch"),
        (dict(rows=1), "invalid signup members or coverage"),
        (dict(end=nov(8)), "invalid signup members or coverage"),
        (dict(sealed_on=nov(9)), "invalid signup manifest"),
    ]:
        reject(lambda: ingest(db, (replace(manifest, **changes), file)), reason)
    for rows in [[("007", nov(7)), ("007", nov(8))], [(None, nov(7))],
                 [(" ", nov(8))], [("X", None)], [("X", nov(10))]]:
        bad = registration(db, folder, 20, rows)
        reject(lambda: ingest(db, bad), "invalid signup members or coverage")
    wrong, path = export(db, folder, dec(7), "app", ["X"])
    reject(lambda: ingest(db, (replace(manifest, digest=wrong.digest), path)),
           "wrong signup columns")
    assert db.execute("SELECT count(*) FROM signup_snapshot").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM signup_member").fetchone() == (0,)
    print("PASS signup invalid version, schema, dates, members, count or digest: 0 headers / 0 rows")


def init(db, folder):
    initialize_calendar(db, SPANS)
    db.execute((HERE / "publication.sql").read_text(encoding="utf-8"))
    db.execute("INSERT INTO signup VALUES ('fixed',?)", [nov(7)])
    invalid_inputs(db, folder)
    original = registration(db, folder, 10, V10)
    assert ingest(db, original) == "LOADED"
    assert ingest(db, original, dec(13)) == "REPLAY"
    assert db.execute("SELECT received_on FROM signup_snapshot").fetchone() == (TODAY,)
    conflict = registration(db, folder, 10, V11)
    reject(lambda: ingest(db, conflict), "conflicting signup snapshot")
    reject(lambda: ingest(db, (replace(original[0], end=nov(11)), original[1])),
           "conflicting signup snapshot")
    assert ingest(db, registration(db, folder, 11, V11)) == "LOADED"
    assert ingest(db, registration(db, folder, 13, [])) == "LOADED"
    assert ingest(db, registration(db, folder, 14, V12), dec(13)) == "LOADED"
    for day, origin, members in [
        (7, "app", ["007", "007"]), (7, "web", ["007"]),
        (8, "app", ["7"]), (8, "web", []),
        (9, "app", ["N"]), (9, "mini", []),
    ]:
        assert load_batch(db, *export(db, folder, dec(day), origin, members),
                          received_on=TODAY) == "LOADED"


def unavailable(db):
    for key, version in [("missing", 99), ("future", 14)]:
        reject(lambda: publish(db, key, *PARAMS, version), "signup snapshot unavailable")
        absent(db, key)
    reject(lambda: publish(db, "outside", 1, nov(6), nov(10), TODAY, 30, 10),
           "signup window outside snapshot")
    absent(db, "outside")
    reject(lambda: publish(db, "bool", *PARAMS, True), "invalid signup version")
    absent(db, "bool")
    empty = publish(db, "empty", *PARAMS, 13)
    assert empty.parameters == (*PARAMS, 13) and empty.cells == empty.inputs == []
    assert publish(db, "empty", *empty.parameters) == empty
    print("PASS signup absent, future and out-of-range rejected; sealed empty saved, replay preserves receipt")


def deliver(db, folder, other):
    original = publish(db, "early", *PARAMS, 10)
    assert original.cells[0][2:] == ("READY", 1, 1, 1, 100.0)
    assert original.cells[1][2:] == ("MISSING_MINI", 1, None, None, None)
    assert original.cells[-1][2:] == ("TOTAL", 2, 1, 1, 100.0)
    assert len(original.inputs) == 4
    mini = export(other, folder, dec(8), "mini", ["7"])
    newest = registration(other, folder, 12, V12)

    def arrive():
        absent(other, "corrected")
        assert ingest(other, newest) == "LOADED"
        assert load_batch(other, *mini, received_on=TODAY) == "LOADED"
        absent(other, "corrected")

    with between_cells_and_files(arrive):
        corrected = publish(db, "corrected", *PARAMS, signup_version=11)
    assert corrected.inputs == original.inputs
    assert corrected.cells[0][2:] == ("READY", 1, 1, 0, 0.0)
    assert corrected.cells[1] == original.cells[1]
    assert corrected.cells[-1][2:] == ("TOTAL", 2, 1, 0, 0.0)
    print("PASS signup v10 -> v11 with mini missing: 1/1 -> 0/1; concurrent v12 + mini excluded")

    old = publish(db, "old-full", *PARAMS, 10)
    new = publish(db, "new-full", *PARAMS, 11)
    assert old.inputs == new.inputs and len(new.inputs) == 5
    assert old.cells[-1][2:] == ("TOTAL", 2, 2, 2, 100.0)
    assert new.cells[-1][2:] == ("TOTAL", 2, 2, 0, 0.0)
    assert [row[:4] for row in old.cells] == [row[:4] for row in new.cells]
    print("PASS D30 same 5 visit files, dates exchanged: v10=2/2 v11=0/2; 007 distinct from 7")

    changed = publish(db, "replace", *PARAMS, 12)
    assert changed.cells == [(nov(8), dec(8), "READY", 1, 1, 0, 0.0),
                             (nov(9), dec(9), "READY", 2, 2, 1, 50.0),
                             (None, None, "TOTAL", 3, 3, 1, 33.33)]
    assert [(row[0], row[1]) for row in changed.inputs] == [
        (dec(8), "app"), (dec(8), "mini"), (dec(8), "web"),
        (dec(9), "app"), (dec(9), "mini")]
    print("PASS signup v12 replacement: removed 7, no Dec 7 receipts, Dec 9 app+mini; 1/3")

    fixed = publish(db, "fixed", *PARAMS)
    assert fixed.parameters == PARAMS and fixed.cells[-1][3:] == (1, 1, 0, 0.0)
    for key, params in [("early", (*PARAMS, 11)), ("corrected", PARAMS),
                        ("fixed", (*PARAMS, 11))]:
        reject(lambda: publish(db, key, *params), "release id already used for different parameters")
    assert publish(db, "early", *original.parameters) == original
    assert publish(db, "corrected", *corrected.parameters) == corrected
    return original, corrected, old, new, changed


def interrupt(path, stage):
    db = duckdb.connect(path)
    if stage == "before":
        with between_cells_and_files(lambda: os._exit(51)):
            publish(db, "draft", *PARAMS, 10)
    else:
        publish(db, "sent", *PARAMS, 11)
        os._exit(52)


def run(folder):
    path = str(folder / "retention.duckdb")
    with duckdb.connect(path) as db, duckdb.connect(path) as other:
        init(db, folder)
        unavailable(db)
        early, corrected, old, new, changed = deliver(db, folder, other)

        def win():
            assert publish(other, "race-version", *PARAMS, 11) == new

        with between_cells_and_files(win):
            try:
                publish(db, "race-version", *PARAMS, 10)
            except (duckdb.ConstraintException, duckdb.TransactionException) as exc:
                assert "race-version" in str(exc), exc
            else:
                raise AssertionError("two versions won the same release id")

    for stage, status in [("before", 51), ("after", 52)]:
        child = subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys; from verify_snapshots import interrupt; interrupt(*sys.argv[1:])",
             path, stage], cwd=HERE, timeout=25, check=False)
        assert child.returncode == status, child.returncode
    with duckdb.connect(path) as db:
        absent(db, "draft")
        assert publish(db, "draft", *PARAMS, 10) == old
        assert read_release(db, "sent") == new
        assert publish(db, "sent", *PARAMS, 11) == new
        for key, expected in [("early", early), ("corrected", corrected), ("replace", changed),
                              ("old-full", old), ("new-full", new), ("race-version", new)]:
            assert read_release(db, key) == expected
        print("PASS signup same id fixed/version changes rejected; race won by v11; two child exits recovered")
        audit = db.execute(AUDIT).fetchall()
        assert audit == [("corrected", 11, 1, 0, 1, 4), ("early", 10, 1, 1, 1, 4),
                         ("new-full", 11, 1, 0, 2, 5), ("old-full", 10, 1, 2, 2, 5),
                         ("replace", 12, 1, 1, 3, 5)]
        print("PASS signup publication audit", audit)

        # Failure injection only. Deleting one source row must not change prior releases.
        db.execute("DELETE FROM signup_member WHERE signup_version=11 AND member_id='007'")
        reject(lambda: publish(db, "damaged", *PARAMS, 11), "incomplete signup snapshot")
        absent(db, "damaged")
        assert publish(db, "sent", *PARAMS, 11) == new
        print("PASS signup source lost a row: fresh release refused, saved report unchanged")


AUDIT = """SELECT p.release_id, p.signup_version, p.edition, c.retained, c.observed_signups,
       (SELECT count(*) FROM published_input i WHERE i.release_id=p.release_id) AS receipts
FROM publication p JOIN published_cell c USING (release_id)
WHERE c.status='TOTAL' AND p.release_id IN ('early','corrected','old-full','new-full','replace')
ORDER BY p.release_id"""


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory(prefix="retention-snapshots-") as tmp:
        run(Path(tmp))
