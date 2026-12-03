import argparse
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


LAB_DIR = Path(__file__).resolve().parent


def run_migration(binary, migration_dir, database, *command):
    return subprocess.run(
        [str(binary), "-dir", str(migration_dir), "sqlite3", str(database), *command],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def read_database(database):
    with closing(sqlite3.connect(database)) as connection:
        columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(shipment)"))
        rows = connection.execute("SELECT * FROM shipment ORDER BY id").fetchall()
        versions = [
            row[0]
            for row in connection.execute(
                "SELECT version_id FROM goose_db_version WHERE is_applied = 1 ORDER BY id"
            )
        ]
    return columns, rows, versions


def require_success(result):
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)


def expect_state(database, expected):
    actual = read_database(database)
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


def verify(binary):
    with TemporaryDirectory(prefix="goose-shipment-") as temporary:
        root = Path(temporary)
        database = root / "shipments.sqlite3"
        staging = root / "migrations"
        staging.mkdir()
        shutil.copyfile(
            LAB_DIR / "migrations/00001_create_shipments.sql", staging / "00001_create_shipments.sql"
        )
        version_two = staging / "00002_add_tracking.sql"
        shutil.copyfile(LAB_DIR / "fixtures/00002_failure.sql", version_two)

        require_success(run_migration(binary, staging, database, "up-to", "1"))
        original = (("id", "status"), [(101, "READY")], [0, 1])
        expect_state(database, original)

        failed = run_migration(binary, staging, database, "up")
        if failed.returncode == 0 or "UNIQUE constraint failed" not in failed.stderr + failed.stdout:
            raise AssertionError(f"expected duplicate-key rejection, got {failed.stderr or failed.stdout!r}")
        expect_state(database, original)
        print("Failed v2: duplicate key, column rolled back, migration history still [0, 1]")

        shutil.copyfile(LAB_DIR / "migrations/00002_add_tracking.sql", version_two)
        require_success(run_migration(binary, staging, database, "up"))
        completed = (("id", "status", "tracking_status"), [(101, "READY", "PENDING_LABEL")], [0, 1, 2])
        expect_state(database, completed)
        require_success(run_migration(binary, staging, database, "up"))
        expect_state(database, completed)
        print("Corrected v2: PENDING_LABEL, migration history [0, 1, 2], repeated up unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("goose", type=Path, help="Path to the official Goose executable")
    verify(parser.parse_args().goose.resolve(strict=True))
