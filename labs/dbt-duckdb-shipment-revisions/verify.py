import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import duckdb


SOURCE = Path(__file__).resolve().parent


def load_batch(database, rows):
    with duckdb.connect(str(database)) as connection:
        connection.execute("create schema if not exists raw")
        connection.execute("""
            create table if not exists raw.shipment_batch (
                shipment_id varchar,
                revision integer,
                amount_cents bigint not null,
                primary key (shipment_id, revision)
            )
        """)
        connection.execute("delete from raw.shipment_batch")
        connection.executemany("insert into raw.shipment_batch values (?, ?, ?)", rows)


def build(dbt, project, database, label, expected):
    result = subprocess.run(
        [dbt, "build", "--project-dir", str(project), "--profiles-dir", str(project)],
        cwd=project,
        env={
            **os.environ,
            "WAREHOUSE_DBT_DB": str(database),
            "DBT_USE_COLORS": "false",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=40,
    )
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)

    with duckdb.connect(str(database), read_only=True) as connection:
        actual = connection.execute("""
            select shipment_id, revision, amount_cents
            from shipment_fees
            order by shipment_id
        """).fetchall()
    if actual != expected:
        raise AssertionError(f"{label}: got {actual}, expected {expected}")
    print(f"{label}: {actual}; total {sum(row[2] for row in actual)} cents", flush=True)
    print("\n".join(line for line in result.stdout.splitlines() if "PASS=" in line), flush=True)


def verify(project, dbt):
    database = project / "warehouse.duckdb"

    initial = [("S101", 1, 1250), ("S102", 1, 2050)]
    load_batch(database, initial)
    build(dbt, project, database, "initial build", initial)

    next_batch = [("S101", 2, 1300), ("S101", 3, 1500), ("S103", 1, 700)]
    load_batch(database, next_batch)
    updated = [("S101", 3, 1500), ("S102", 1, 2050), ("S103", 1, 700)]
    build(dbt, project, database, "merge new revisions", updated)

    delayed_batch = [("S101", 2, 1300), ("S103", 1, 700), ("S104", 1, 100)]
    load_batch(database, delayed_batch)
    after_delayed_batch = [*updated, ("S104", 1, 100)]
    build(dbt, project, database, "merge stale and new revisions", after_delayed_batch)
    build(dbt, project, database, "replay same batch", after_delayed_batch)


def main():
    dbt = shutil.which("dbt")
    if dbt is None:
        raise SystemExit("Install requirements.txt in the active Python environment.")

    with TemporaryDirectory(prefix="dbt-shipment-revisions-") as temp:
        project = Path(temp)
        for config in ("dbt_project.yml", "profiles.yml"):
            shutil.copyfile(SOURCE / config, project / config)
        shutil.copytree(SOURCE / "models", project / "models")
        verify(project, dbt)


if __name__ == "__main__":
    main()
