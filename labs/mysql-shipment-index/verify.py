"""Compare MySQL shipment query results and the measured access plan."""

from pathlib import Path
import re
import secrets
import subprocess
import time
from uuid import uuid4


IMAGE = "mysql:8.4.13@sha256:8c233bad33d520a7aae1c1e619c3a9775f4a1ba2d463d692fada04ec7f40be00"
LAB = Path(__file__).resolve().parent
INDEX = "ix_shop_shipped"


def mysql(command, statement, *, check=True):
    result = subprocess.run(command, input=statement, text=True, capture_output=True, timeout=15)
    if result.returncode:
        if check:
            raise RuntimeError(result.stderr.strip())
        return None
    return result.stdout.strip()


def mysql_version(command):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        version = mysql(command, "SELECT VERSION();", check=False)
        if version:
            return version
        time.sleep(0.4)
    raise TimeoutError("The lab MySQL server did not become ready within 60 seconds")


def examine_access(plan, iterator):
    for line in plan.splitlines():
        if iterator in line:
            actual = re.search(r"\(actual time=[^)]* rows=(\d+) loops=1\)", line)
            if actual:
                return int(actual[1]), line.strip()
    raise AssertionError(f"Expected a single-loop {iterator} with actual rows. Plan:\n{plan}")


def verify(command):
    mysql(command, (LAB / "setup.sql").read_text())
    query = (LAB / "query.sql").read_text()
    explain = "EXPLAIN ANALYZE FORMAT=TREE " + query

    before = mysql(command, query)
    before_plan = mysql(command, explain)
    before_rows, before_access = examine_access(before_plan, "Table scan on shipment_history")

    mysql(command, f"CREATE INDEX {INDEX} ON shipment_history (shop_id, shipped_at); "
          "ANALYZE TABLE shipment_history;")
    after = mysql(command, query)
    after_plan = mysql(command, explain)
    after_rows, after_access = examine_access(after_plan, f"Index range scan on shipment_history using {INDEX}")
    result_count = len(after.splitlines())

    if before != after or result_count != 29:
        raise AssertionError(f"Expected the same 29 ordered rows before and after the index, got {result_count}")
    if (before_rows, after_rows) != (20000, result_count):
        raise AssertionError(f"Unexpected access iterator rows: {before_rows} -> {after_rows}")

    print(before_access)
    print(after_access)
    print(f"Rows returned by the access iterator: {before_rows} -> {after_rows}")
    print(f"Ordered shipment results unchanged: {result_count}")


def run():
    container = "mcl-mysql-shipment-index-" + uuid4().hex[:12]
    password = secrets.token_hex(16)
    try:
        started = subprocess.run(
            ["docker", "run", "-d", "--name", container, "--network", "none",
             "-e", "MYSQL_RANDOM_ROOT_PASSWORD=yes", "-e", "MYSQL_DATABASE=shipment",
             "-e", "MYSQL_USER=shipment_lab", "-e", f"MYSQL_PASSWORD={password}", IMAGE],
            capture_output=True, text=True, timeout=240,
        )
        if started.returncode:
            raise RuntimeError(started.stderr.strip())
        command = [
            "docker", "exec", "-i", "-e", f"MYSQL_PWD={password}", container,
            "mysql", "--protocol=TCP", "--get-server-public-key", "--batch", "--raw",
            "--skip-column-names", "--connect-timeout=3",
            "-h", "127.0.0.1", "-u", "shipment_lab", "-D", "shipment",
        ]
        print("MySQL", mysql_version(command))
        verify(command)
    finally:
        subprocess.run(["docker", "rm", "-fv", container], capture_output=True, timeout=30)


if __name__ == "__main__":
    run()
