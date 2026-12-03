"""Verify sharding routes against the physical SQL received by MySQL."""

import os
from pathlib import Path
import re
import secrets
import subprocess
import time
from uuid import uuid4


IMAGE = "mysql:8.4.13@sha256:8c233bad33d520a7aae1c1e619c3a9775f4a1ba2d463d692fada04ec7f40be00"
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def mysql(container, user, password, sql, *, check=True):
    command = ["docker", "exec", "-i", "-e", f"MYSQL_PWD={password}", container,
               "mysql", "--batch", "--raw", "--skip-column-names", "-u", user]
    if user == "order_lab":
        command.extend(["--protocol=TCP", "-h", "127.0.0.1",
                        "--get-server-public-key", "--connect-timeout=3", "-D", "order_lab"])
    result = subprocess.run(command, input=sql, capture_output=True, text=True, timeout=15)
    if result.returncode:
        if check:
            raise RuntimeError(result.stderr.strip())
        return None
    return result.stdout.strip()


def wait_for_mysql(container, password):
    deadline = time.monotonic() + 70
    while time.monotonic() < deadline:
        version = mysql(container, "order_lab", password, "SELECT VERSION();", check=False)
        if version:
            return version
        time.sleep(0.4)
    raise TimeoutError("The lab's MySQL server did not become ready within 70 seconds")


def verify_routes(container, root_password):
    output = mysql(container, "root", root_password, """
        SELECT argument FROM mysql.general_log
        WHERE command_type = 'Query'
          AND argument LIKE 'SELECT order_id, order_status FROM %'
        ORDER BY event_time;
    """)
    queries = [" ".join(statement.replace("`", "").lower().split()) for statement in output.splitlines()]
    expected = {
        "1001 by ID": r"from t_order_1 where order_id\s*=\s*1001",
        "1002 by ID": r"from t_order_0 where order_id\s*=\s*1002",
        "NEW without shard key, table 0": r"from t_order_0 where order_status\s*=\s*'new'",
        "NEW without shard key, table 1": r"from t_order_1 where order_status\s*=\s*'new'",
    }
    matches = {
        name: sum(bool(re.search(pattern, statement)) for statement in queries)
        for name, pattern in expected.items()
    }
    if len(queries) != len(expected) or set(matches.values()) != {1}:
        raise AssertionError(f"Unexpected routing evidence {matches!r}. MySQL queries: {output!r}")
    print("MySQL received two single-table ID queries and one two-table status query:")
    print(output)


def run():
    container = "mcl-sharded-orders-" + uuid4().hex[:12]
    password = secrets.token_hex(20)
    root_password = secrets.token_hex(20)
    try:
        process = subprocess.run([
            "docker", "run", "-d", "--name", container, "--publish", "127.0.0.1::3306",
            "-e", "MYSQL_DATABASE=order_lab", "-e", "MYSQL_USER=order_lab",
            "-e", f"MYSQL_PASSWORD={password}", "-e", f"MYSQL_ROOT_PASSWORD={root_password}",
            IMAGE, "--general-log=ON", "--log-output=TABLE",
        ], capture_output=True, text=True, timeout=240)
        if process.returncode:
            raise RuntimeError(process.stderr.strip())

        print("MySQL", wait_for_mysql(container, password), flush=True)
        mysql(container, "order_lab", password, (HERE / "schema.sql").read_text(encoding="utf-8"))
        binding = subprocess.check_output(["docker", "port", container, "3306/tcp"], text=True, timeout=10).strip()
        if not binding.startswith("127.0.0.1:"):
            raise RuntimeError(f"Expected a loopback port, got {binding!r}")
        env = {**os.environ, "MCL_ORDERS_MYSQL_PORT": binding.rsplit(":", 1)[1],
               "MCL_ORDERS_MYSQL_PASSWORD": password}
        subprocess.run([
            "./mvnw", "-B", "-ntp", "-f", str(HERE / "pom.xml"), "clean", "test",
        ], cwd=ROOT, env=env, check=True, timeout=420)
        verify_routes(container, root_password)
    finally:
        subprocess.run(["docker", "rm", "-fv", container], capture_output=True, timeout=30)


if __name__ == "__main__":
    run()
