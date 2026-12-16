"""Exercise a same-day delivery crossing two saved D30 reports in real DuckDB."""
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

import publication
from load import HERE, load_batch, report
from publication import publish, read_release
from verify import END, START, TODAY, export, seed_signups

PARAMS = (1, START, END, TODAY, 30)
TOMORROW = TODAY + timedelta(days=1)


@contextmanager
def between_cells_and_files(action):
    """Insert a deterministic pause between two real writes, without changing SQL."""
    copy_inputs = publication._copy_inputs

    def paused(db, key):
        # Restore before action so a second publisher runs normally.
        publication._copy_inputs = copy_inputs
        action()
        copy_inputs(db, key)

    publication._copy_inputs = paused
    try:
        yield
    finally:
        publication._copy_inputs = copy_inputs


def stop_writer(path, phase):
    db = duckdb.connect(path)
    if phase == "before":
        with between_cells_and_files(lambda: os._exit(41)):
            publish(db, "draft", *PARAMS)
    else:
        # Exit after commit, before returning any result to the parent.
        publish(db, "morning", *PARAMS)
        os._exit(42)


def run_writer(path, phase, expected):
    child = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; from verify_publication import stop_writer; stop_writer(*sys.argv[1:])",
         path, phase], cwd=HERE, timeout=30, check=False)
    assert child.returncode == expected, child.returncode


def absent(db, key):
    for table in ("publication", "published_cell", "published_input"):
        assert db.execute(f"SELECT count(*) FROM {table} WHERE release_id=?", [key]).fetchone() == (0,)
    try:
        read_release(db, key)
    except KeyError:
        return
    raise AssertionError("missing release treated as an empty report")


def rejected(db, key, *params):
    try:
        publish(db, key, *params)
    except ValueError:
        return
    raise AssertionError(f"accepted invalid release: {key}, {params}")


def verify(folder):
    path = str(folder / "retention.duckdb")
    early_inputs = []
    with duckdb.connect(path) as db:
        for schema in ("schema.sql", "publication.sql"):
            db.execute((HERE / schema).read_text(encoding="utf-8"))
        seed_signups(db)

        def send(day, origin, ids, edition=1, received=TODAY):
            m, file = export(db, folder, date(2026, 12, day), origin, ids, edition)
            assert load_batch(db, m, file, received_on=received) == "LOADED"
            return (m.visit_day, origin, len(ids), m.digest, m.sealed_on, received)

        # Neither an unrelated date, another edition nor a later receipt may leak in.
        send(6, "app", ["A"])
        send(9, "web", ["D"], edition=2)
        send(10, "app", ["E"], received=TOMORROW)
        early_inputs.extend([send(7, "app", ["A", "A"]), send(7, "web", ["A"]),
                             send(8, "app", []), send(8, "web", []), send(9, "app", ["D"])])
        web, file = export(db, folder, date(2026, 12, 9), "web", ["D"])
        early = report(db, *PARAMS)
        assert early[1][2:] == ("READY", 1, 1, 0, 0.0)
        assert early[2][2:] == ("MISSING_WEB", 1, None, None, None)
        assert early[-1][2:] == ("TOTAL", 8, 3, 1, 33.33)

    run_writer(path, "before", 41)
    with duckdb.connect(path) as db:
        absent(db, "draft")
        assert publish(db, "draft", *PARAMS) == (PARAMS, early, early_inputs)
    print("PASS exit before commit: header/cells/inputs=0/0/0; same id retry=1/3")

    run_writer(path, "after", 42)
    with duckdb.connect(path) as db, duckdb.connect(path) as importer:
        morning = read_release(db, "morning")
        assert morning == (PARAMS, early, early_inputs)

        def deliver_web():
            absent(importer, "during")
            assert load_batch(importer, web, file, received_on=TODAY) == "LOADED"
            assert report(importer, *PARAMS)[-1][4:] == (4, 2, 50.0)
            absent(importer, "during")

        with between_cells_and_files(deliver_web):
            assert publish(db, "during", *PARAMS) == morning
        print("PASS web committed between writes: partial release hidden; snapshot=1/3 inputs=5")

        late = report(db, *PARAMS)
        late_inputs = early_inputs + [(web.visit_day, "web", 1, web.digest, web.sealed_on, TODAY)]
        assert late[2][2:] == ("READY", 1, 1, 1, 100.0)
        assert late[-1][2:] == ("TOTAL", 8, 4, 2, 50.0)
        assert publish(db, "morning", *PARAMS) == morning
        evening = publish(db, "evening", *PARAMS)
        assert evening == (PARAMS, late, late_inputs)
        print("PASS lost reply: morning replay=1/3 inputs=5; live and evening=2/4 inputs=6")
        print("PASS Dec 8 sealed zero=0/1; Dec 9 MISSING_WEB -> 1/1; other edition/day excluded")

        for index, value in enumerate([2, date(2026, 11, 2), TODAY, TOMORROW, 7]):
            changed = list(PARAMS)
            changed[index] = value
            rejected(db, "morning", *changed)
        rejected(db, "morning", True, *PARAMS[1:])
        rejected(db, " ", *PARAMS)
        assert read_release(db, "morning") == morning
        empty = publish(db, "empty", 1, date(2026, 10, 1), START, TODAY)
        assert empty.cells == [] and empty.inputs == []
        absent(db, "unknown")
        print("PASS changed parameters rejected; no signups saved as empty; unknown id absent")

        def competing_release():
            assert publish(importer, "race", *PARAMS) == evening

        with between_cells_and_files(competing_release):
            try:
                publish(db, "race", *PARAMS)
            except duckdb.ConstraintException as error:
                assert "Duplicate key" in str(error) and "race" in str(error), error
            else:
                raise AssertionError("both publications committed")

        # Different parameters, no child rows for the losing writer: conflict at COMMIT.
        def other_window():
            assert publish(importer, "clash", *PARAMS) == evening

        with between_cells_and_files(other_window):
            try:
                publish(db, "clash", *empty.parameters)
            except duckdb.TransactionException as error:
                assert "clash" in str(error), error
            else:
                raise AssertionError("same id silently replaced the winning parameters")

    with duckdb.connect(path) as db:
        rejected(db, "clash", *empty.parameters)
        assert read_release(db, "clash") == evening
        print("PASS same id conflicts at file insert and header commit; different request stays rejected")
        assert publish(db, "race", *PARAMS) == evening
        for key, expected in [("draft", morning), ("morning", morning), ("during", morning), ("evening", evening),
                              ("empty", empty), ("race", evening)]:
            assert read_release(db, key) == expected
        assert db.execute("SELECT count(*) FROM publication WHERE release_id='race'").fetchone() == (1,)
    print(f"PASS DuckDB {duckdb.__version__} competing publishers: one commit; reopen matches all releases")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with TemporaryDirectory(prefix="retention-publication-") as tmp:
        verify(Path(tmp))
