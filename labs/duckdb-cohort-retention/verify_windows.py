"""Cross-check each DuckDB window against sets from the producer's input."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from load import HERE, load_batch, report
from publication import publish, read_release
from verify import export

START = date(2026, 11, 29)
HORIZONS = (1, 3, 7, 14, 30)
MEMBERS = ["001", "1", "X", "x", "M", "Z"]
SIGNUPS = {
    START: MEMBERS[:2],
    START + timedelta(days=1): MEMBERS[2:5],
    START + timedelta(days=2): MEMBERS[5:],
}


def prepare(db, folder):
    db.execute((HERE / "schema.sql").read_text(encoding="utf-8"))
    for day, cohort in SIGNUPS.items():
        db.executemany("INSERT INTO signup VALUES (?,?)", [(k, day) for k in cohort])

    days = sorted({day + timedelta(days=n) for day in SIGNUPS for n in HORIZONS})
    deliveries = {}
    for edition in (1, 2):
        for i, day in enumerate(days):
            for j, origin in enumerate(("app", "web")):
                if (i + j + edition) % 7 == 0:
                    continue
                ids = [k for ix, k in enumerate(MEMBERS) if (ix + j + i + edition) % 3 == 0]
                received = day + timedelta(days=1 + (j + i) % 2)
                batch = export(db, folder, day, origin, ids + ids[:1], edition)
                assert load_batch(db, *batch, received_on=received) == "LOADED"
                deliveries[edition, day, origin] = (received, set(ids), batch[0])
    return deliveries


def expected(deliveries, edition, today, n):
    total = returns = 0
    for signup, cohort in SIGNUPS.items():
        target = signup + timedelta(days=n)
        visits, missing = set(), []
        for origin in ("app", "web"):
            delivery = deliveries.get((edition, target, origin))
            if delivery is None or delivery[0] > today:
                missing.append(origin)
            else:
                visits.update(delivery[1])
        size = len(cohort)
        if target >= today or missing:
            status = "NOT_DUE"
            if target < today:
                status = "MISSING_BOTH" if len(missing) == 2 else "MISSING_" + missing[0].upper()
            yield signup, target, status, size, None, None, None
            continue
        count = len(set(cohort) & visits)
        yield signup, target, "READY", size, size, count, round(count * 100 / size, 2)
        total += size
        returns += count

    rate = round(returns * 100 / total, 2) if total else None
    yield None, None, "TOTAL", len(MEMBERS), total or None, returns if total else None, rate


def verify(folder):
    with duckdb.connect(str(folder / "matrix.duckdb")) as db:
        deliveries = prepare(db, folder)
        db.execute((HERE / "publication.sql").read_text(encoding="utf-8"))
        checks, ready, pending = 0, set(), set()
        for edition in (1, 2):
            for cutoff in (1, 4, 9, 16, 33, 35):
                today = START + timedelta(days=cutoff)
                for n in HORIZONS:
                    rows = report(db, edition, START, START + timedelta(days=3), today, n)
                    want = list(expected(deliveries, edition, today, n))
                    assert rows == want, (edition, today, n, rows, want)
                    key = f"{edition}/{cutoff}/D{n}"
                    params = (edition, START, START + timedelta(days=3), today, n)
                    saved = publish(db, key, *params)
                    assert saved.parameters == params
                    assert saved == read_release(db, key) and saved.cells == want
                    targets = {day + timedelta(days=n) for day in SIGNUPS}
                    expected_files = sorted(
                        (day, source, m.row_count, m.digest, m.sealed_on, received)
                        for (version, day, source), (received, _, m) in deliveries.items()
                        if version == edition and day in targets and received <= today
                    )
                    assert saved.inputs == expected_files
                    for row in rows[:-1]:
                        (ready if row[2] == "READY" else pending).add(n)
                    checks += 1
        assert ready == pending == set(HORIZONS)
        print(f"PASS files={len(deliveries)} reports={checks} cells={checks * len(SIGNUPS)} "
              f"totals={checks} ready/pending={sorted(ready)}")
        print(f"PASS archived reports={checks} cells, totals and visible receipt lists match")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory(prefix="retention-windows-") as folder:
        verify(Path(folder))
