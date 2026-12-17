"""Check exact-day retention across a mini-app launch, a web shutdown and a calendar gap."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from load import HERE, initialize_calendar, load_batch, report
from publication import publish, read_release
from verify import export
from verify_publication import between_cells_and_files


def dec(day):
    return date(2026, 12, day)


SPANS = [
    ("app", dec(7), dec(10)),
    ("web", dec(7), dec(9)),
    ("mini", dec(8), dec(11)),
]


def reject(operation, reason):
    try:
        operation()
    except ValueError as error:
        assert str(error) == reason, error
    else:
        raise AssertionError(f"expected rejection: {reason}")


def check_setup():
    with duckdb.connect() as db:
        reject(lambda: initialize_calendar(db, []), "empty source calendar")
        reject(lambda: initialize_calendar(db, [("app", dec(8), dec(8))]), "invalid source span")
        reject(lambda: initialize_calendar(db, [("unknown", dec(7), dec(8))]), "invalid source span")
        overlap = SPANS + [("mini", dec(9), dec(12))]
        reject(lambda: initialize_calendar(db, overlap), "overlapping source spans")
        assert db.execute("SHOW TABLES").fetchall() == []
        initialize_calendar(db, SPANS + [("app", dec(10), dec(11))])
        assert db.execute("SELECT count(*) FROM source_span").fetchone() == (4,)
    print("PASS invalid spans rejected, overlap rolled back all tables, adjacent spans accepted")


def inject_stale_web(db, folder):
    # Negative fixture only: bypass the import API to model a stray historical row.
    m, path = export(db, folder, dec(9), "web", ["G"])
    db.execute("INSERT INTO receipt VALUES (?,?,?,?,?,?,?)",
               [m.edition, m.visit_day, m.origin, m.row_count, m.digest, m.sealed_on, dec(12)])
    db.execute("INSERT INTO visits BY NAME SELECT * FROM read_parquet(?)", [str(path)])
    assert db.execute("""
        SELECT count(DISTINCT member_id) FROM visits
        WHERE visit_day=? AND edition=1 AND member_id IN ('F','G')
    """, [dec(9)]).fetchone() == (2,)


def verify(folder, n):
    # Keep the visit days fixed. The signup dates must move with the chosen window.
    delta = timedelta(days=n)
    params = (1, dec(7) - delta, dec(13) - delta, dec(12), n)
    path = str(folder / f"schedule-{n}.duckdb")
    with duckdb.connect(path) as db, duckdb.connect(path) as importer:
        initialize_calendar(db, SPANS)
        db.execute((HERE / "publication.sql").read_text(encoding="utf-8"))
        cohorts = [(7, "AB"), (8, "CDE"), (9, "FG"), (10, "H"), (11, "I"), (12, "J")]
        db.executemany("INSERT INTO signup VALUES (?,?)",
                       [(member, dec(day) - delta) for day, ids in cohorts for member in ids])

        def send(day, source, members, edition=1):
            batch = export(importer, folder, dec(day), source, members, edition)
            assert load_batch(importer, *batch, received_on=dec(12)) == "LOADED"

        def live():
            return report(db, *params)

        assert [row[2] for row in live()[:-1]] == [
            "MISSING_BOTH", "MISSING_APP_MINI_WEB", "MISSING_APP_MINI",
            "MISSING_MINI", "NO_PLAN", "NOT_DUE"]
        assert live()[-1][3:] == (10, None, None, None)
        # Reject empty files too. No receipt can stand in for an expected source.
        for day, source in [(7, "mini"), (9, "web"), (10, "app"), (11, "mini")]:
            batch = export(importer, folder, dec(day), source, [])
            reject(lambda: load_batch(importer, *batch, received_on=dec(12)),
                   "source not scheduled for visit day")
        assert db.execute("SELECT count(*) FROM receipt").fetchone() == (0,)
        if n == 30:
            print("PASS early mini / retired web / inactive app / uncovered day: no receipts")

        send(7, "app", ["A"])
        send(7, "web", ["A"])  # Received after shutdown for a still-required visit day.
        send(8, "app", ["C", "C"])
        send(8, "web", ["C"])
        send(8, "mini", ["E"], edition=2)
        send(9, "app", ["F"])
        inject_stale_web(importer, folder)
        assert live()[2][2:] == ("MISSING_MINI", 2, None, None, None)
        send(9, "mini", [])
        send(10, "mini", [])
        # Neither other editions nor dormant sources nor a reader's future can fill gaps.
        assert report(db, *params[:3], dec(11), n)[0][2] == "MISSING_BOTH"
        assert [row[2:] for row in live()] == [
            ("READY", 2, 2, 1, 50.0),
            ("MISSING_MINI", 3, None, None, None),
            ("READY", 2, 2, 1, 50.0),
            ("READY", 1, 1, 0, 0.0),
            ("NO_PLAN", 1, None, None, None),
            ("NOT_DUE", 1, None, None, None),
            ("TOTAL", 10, 5, 2, 40.0),
        ]
        if n == 30:
            print("PASS stale web sees 2/2 without filtering, scheduled=1/2; mini only=0/1")
            print("PASS missing mini blocks Dec 8; Dec 11 NO_PLAN and Dec 12 NOT_DUE excluded")

        late = export(importer, folder, dec(8), "mini", ["C", "D", "D"])

        def deliver():
            assert load_batch(importer, *late, received_on=dec(12)) == "LOADED"

        before = live()
        assert [row[:2] for row in before[:-1]] == [(dec(d) - delta, dec(d)) for d, _ in cohorts]
        with between_cells_and_files(deliver):
            morning = publish(db, "morning", *params)
        assert morning.cells == before
        expected = [(dec(d), origin) for d, origins in [
            (7, ["app", "web"]), (8, ["app", "web"]), (9, ["app", "mini"]), (10, ["mini"])
        ] for origin in origins]
        assert [r[:2] for r in morning.inputs] == expected
        assert load_batch(importer, *late, received_on=dec(12)) == "REPLAY"
        changed = export(importer, folder, dec(8), "mini", ["E"])
        reject(lambda: load_batch(importer, *changed, received_on=dec(12)), "conflicting delivery")
        evening = publish(db, "evening", *params)
        assert evening.cells[1][2:] == ("READY", 3, 3, 2, 66.67)
        assert evening.cells[-1][2:] == ("TOTAL", 10, 8, 4, 50.0)
        assert [r[:2] for r in evening.inputs] == sorted(expected + [(dec(8), "mini")])
        assert publish(db, "morning", *params) == morning
        if n == 30:
            print("PASS same-day arrival: morning=2/5 files=7, evening=4/8 files=8, selected=10")
            print("PASS Dec 8 app+web+mini unique=2/3; replay stable, changed file rejected")

        try:
            initialize_calendar(db, [("app", dec(1), dec(31))])
        except duckdb.CatalogException:
            pass
        else:
            raise AssertionError("replaced a live source calendar")
        assert db.execute("SELECT * FROM source_span ORDER BY origin").fetchall() == sorted(SPANS)
    with duckdb.connect(path, read_only=True) as db:
        assert read_release(db, "morning") == morning
        assert read_release(db, "evening") == evening
        assert report(db, *params) == evening.cells
    if n == 30:
        print("PASS live reinitialization rejected; both releases and current matrix survive reopen")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    check_setup()
    with TemporaryDirectory(prefix="source-calendar-") as folder:
        for n in (1, 3, 7, 14, 30):
            verify(Path(folder), n)
    print("PASS source changes verified at D1, D3, D7, D14, D30")
    assert not Path(folder).exists()
    print("PASS temporary DuckDB and Parquet files removed")
