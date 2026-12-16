"""Run the two-source retention scenario on local Parquet files and a file DB."""
import hashlib
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from load import HERE, Manifest, load_batch, report

START, END = date(2026, 11, 1), date(2026, 12, 1)
TODAY = date(2026, 12, 10)


def export(db, folder, day, origin, members, edition=1):
    """Synthetic producer. Its manifest travels independently of file delivery."""
    path = folder / f"export-{len(list(folder.glob('*.parquet')))}.parquet"
    db.execute("CREATE OR REPLACE TEMP TABLE outgoing AS SELECT * FROM visits LIMIT 0")
    if members:
        db.executemany("INSERT INTO outgoing VALUES (?,?,?,?)",
                       [(edition, day, origin, key) for key in members])
    db.execute("COPY outgoing TO ? (FORMAT PARQUET)", [str(path)])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return Manifest(edition, day, origin, len(members), digest, day + timedelta(days=1)), path


def seed_signups(db):
    db.executemany("INSERT INTO signup VALUES (?, ?)", [
        (key, date(2026, 11, day)) for key, day in zip("ABCDEFGH", [7, 7, 8, 9, 10, 10, 10, 11])
    ])


def verify(folder):
    dbfile = str(folder / "cohorts.duckdb")
    with duckdb.connect(dbfile) as writer, duckdb.connect(dbfile) as reader:
        writer.execute((HERE / "schema.sql").read_text(encoding="utf-8"))
        seed_signups(writer)

        def send(day, origin, members, edition=1):
            batch = export(writer, folder, date(2026, 12, day), origin, members, edition)
            assert load_batch(writer, *batch, received_on=TODAY) == "LOADED"
            return batch

        def read():
            return report(reader, 1, START, END, TODAY)

        send(7, "app", ["A", "A"])
        send(7, "web", ["A", "C"])  # C is one day early.
        send(8, "app", [])
        send(8, "web", [])
        app = send(9, "app", ["D"])
        assert load_batch(writer, *app, received_on=TODAY) == "REPLAY"
        send(9, "web", ["D"], edition=2)  # wrong edition cannot complete edition 1
        # Filtering by the reader's date alone would let a premature empty
        # delivery become a permanent 0% as soon as the day rolls over.
        tomorrow = TODAY + timedelta(days=1)
        early, empty = export(writer, folder, TODAY, "app", [])
        unsealed = replace(early, sealed_on=TODAY)
        for manifest, received in [(early, TODAY), (unsealed, TODAY), (unsealed, tomorrow)]:
            try:
                load_batch(writer, manifest, empty, received_on=received)
            except ValueError as exc:
                assert str(exc) == "premature or future seal"
            else:
                raise AssertionError("accepted a premature batch")
        assert report(reader, 1, START, END, tomorrow)[3][2] == "MISSING_BOTH"

        # Negative controls: do not add per-source unique counts or infer
        # completion from seeing one member in just one of the sources.
        unsafe = reader.execute("""
            SELECT v.visit_day, count(DISTINCT (v.origin, v.member_id))
            FROM visits v JOIN signup s ON v.member_id=s.member_id
                 AND v.visit_day=s.signup_day+30
            WHERE v.edition=1 AND v.visit_day < ?
            GROUP BY v.visit_day ORDER BY v.visit_day
        """, [TODAY]).fetchall()
        assert unsafe == [(date(2026, 12, 7), 2), (date(2026, 12, 9), 1)]
        print("unsafe: Dec 7 counts 2 for one person; Dec 9 sees 1 despite missing web")

        partial = read()
        assert [row[2:] for row in partial] == [
            ("READY", 2, 2, 1, 50.0),
            ("READY", 1, 1, 0, 0.0),
            ("MISSING_WEB", 1, None, None, None),
            ("NOT_DUE", 3, None, None, None),
            ("NOT_DUE", 1, None, None, None),
            ("TOTAL", 8, 3, 1, 33.33),
        ], partial
        assert partial[0][:2] == (date(2026, 11, 7), date(2026, 12, 7))
        assert report(reader, 2, START, END, TODAY)[2][2] == "MISSING_APP"
        before_delivery = report(reader, 1, START, END, date(2026, 12, 8))
        assert before_delivery[0][2:] == ("MISSING_BOTH", 2, None, None, None)
        d1 = report(reader, 1, START, END, TODAY, n=1)
        assert d1[0][2] == "MISSING_BOTH" and d1[-1][4:] == (None, None, None)
        assert report(reader, 1, date(2026, 10, 1), START, TODAY) == []
        print("D30: cross-device=1/2 sealed-empty=0/1 missing-web=NULL today/future=NULL")
        print("before: retained=1 observed=3 selected=8 pct=33.33")

        day = date(2026, 12, 9)
        web, path = export(writer, folder, day, "web", ["D"])
        other, changed = export(writer, folder, day, "web", ["A"])

        def reject(m, file, reason):
            try:
                load_batch(writer, m, file, received_on=TODAY)
            except ValueError as error:
                assert str(error) == reason, error
            except duckdb.ConstraintException:
                assert reason == "invalid member"
            else:
                raise AssertionError(f"unexpected acceptance: {reason}")
            assert read() == partial
            assert reader.execute("""
                SELECT count(*) FROM receipt WHERE edition=1 AND visit_day=? AND origin='web'
            """, [day]).fetchone() == (0,)

        try:
            load_batch(writer, web, folder / "absent.parquet", received_on=TODAY)
        except FileNotFoundError:
            assert read() == partial
        else:
            raise AssertionError("missing file was treated as empty")

        malformed = folder / "empty-wrong-schema.parquet"
        writer.execute("""
            COPY (SELECT 1 AS dummy WHERE FALSE) TO ? (FORMAT PARQUET)
        """, [str(malformed)])
        reject(replace(web, row_count=0, digest=hashlib.sha256(malformed.read_bytes()).hexdigest()),
               malformed, "wrong columns")
        reject(web, changed, "digest mismatch")
        reject(replace(web, row_count=2), path, "wrong count or partition")
        for wrong in [dict(visit_day=TODAY), dict(origin="app"), dict(edition=2)]:
            bad, file = export(writer, folder, wrong.get("visit_day", day),
                               wrong.get("origin", "web"), ["D"], wrong.get("edition", 1))
            reject(replace(web, digest=bad.digest), file, "wrong count or partition")
        reject(*export(writer, folder, day, "web", ["D", None]), "invalid member")
        assert reader.execute("""
            SELECT count(*) FROM visits WHERE edition=1 AND visit_day=? AND origin='web'
        """, [day]).fetchone() == (0,)
        print("rejected: missing file, schema, bytes, count, day, source, edition, null member")

        reader.execute("BEGIN")
        assert read() == partial
        assert load_batch(writer, web, path, received_on=TODAY) == "LOADED"
        assert read() == partial
        reader.execute("COMMIT")
        complete = read()
        assert complete[2][2:] == ("READY", 1, 1, 1, 100.0)
        assert complete[-1][2:] == ("TOTAL", 8, 4, 2, 50.0)
        assert load_batch(writer, web, path, received_on=TODAY) == "REPLAY"
        try:
            load_batch(writer, other, changed, received_on=TODAY)
        except ValueError as error:
            assert str(error) == "conflicting delivery"
        else:
            raise AssertionError("replaced a sealed export")
        assert read() == complete
        send(9, "app", [], edition=2)
        assert report(reader, 2, START, END, TODAY)[-1][4:] == (1, 1, 100.0)
        assert read() == complete
        print("after: old snapshot=1/3 fresh=2/4 pct=50.00 replay=unchanged conflict=rejected")

        for source, ids in [("app", ["E"]), ("web", [])]:
            final = export(writer, folder, TODAY, source, ids)
            assert load_batch(writer, *final, received_on=tomorrow) == "LOADED"
        assert read() == complete
        assert report(reader, 1, START, END, tomorrow)[3][2:] == ("READY", 3, 3, 1, 33.33)
        print("rollover: early empty rejected, next day missing until final pair, then 1/3")

    with duckdb.connect(dbfile, read_only=True) as reopened:
        assert report(reopened, 1, START, END, TODAY) == complete
        assert reopened.execute("""
            SELECT count(*) FROM visits WHERE edition=1 AND visit_day=? AND origin='web'
        """, [day]).fetchone() == (1,)
        print(f"PASS DuckDB {duckdb.__version__} reopen=2/4 edition 1 web rows on Dec 9=1")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory(prefix="retention-") as folder:
        verify(Path(folder))
