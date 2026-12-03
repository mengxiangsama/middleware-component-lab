"""Verify SQL fixtures against a disposable network-isolated MySQL server."""

import os
from pathlib import Path
import secrets
import subprocess
import time
from uuid import uuid4


LAB = Path(__file__).resolve().parent
IMAGE = "mysql:8.4.13.1@sha256:dda33f32f0a2dce4cdbf3ffc3ea4db2a99d8f3fa4f22ad41986995f5b9fa46e5"
EXPECTED = [
    "shipment-101\t1\tinsurance\t4.25\t1",
    "shipment-101\t2\tfreight\t12.30\t1",
    "shipment-102\t1\thandling\t2.00\t1",
    "shipment-102\t2\tdiscount\t-0.25\t1",
    "shipment-103\t1\tfuel\t1.10\t1",
    "shipment-103\t2\tdocumentation\tNULL\t0",
    "shipment-103\t3\tpickup\tNULL\t1",
    "shipment-101\t16.55\t0\t0",
    "shipment-102\t1.75\t0\t0",
    "shipment-103\tNULL\t1\t2",
]


def mysql(command, password, statement):
    return subprocess.run(command, input=statement, text=True, capture_output=True,
                          timeout=15, env=dict(os.environ, MYSQL_PWD=password))


def wait_for_mysql(command, password):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        result = mysql(command, password, "SELECT VERSION();")
        if result.returncode == 0:
            return result.stdout.strip()
        time.sleep(0.4)
    raise RuntimeError(f"Lab MySQL server did not become ready: {result.stderr.strip()}")


def verify(command, password):
    version = wait_for_mysql(command, password)
    if version != "8.4.13":
        raise AssertionError(f"Unexpected MySQL version: {version}")
    print(f"MySQL SELECT VERSION()={version}, official image tag=8.4.13.1")

    extracted = mysql(command, password, (LAB / "fees.sql").read_text(encoding="utf-8"))
    if extracted.returncode:
        raise RuntimeError(extracted.stderr.strip())
    actual = extracted.stdout.splitlines()
    if actual != EXPECTED:
        raise AssertionError(f"Unexpected fee lines or totals: {actual!r}")
    print("shipment\tposition\tfee_code\tfee_amount\tamount_present")
    print("\n".join(actual[:7]))
    print("shipment\tfee_total\tmissing_fields\tunresolved_amounts")
    print("\n".join(actual[7:]))

    rejected = mysql(command, password, (LAB / "bad-contract.sql").read_text(encoding="utf-8"))
    if (rejected.stdout.strip() != "1" or rejected.returncode == 0
            or not rejected.stderr.startswith("ERROR 3666 (2203F)")
            or "fee_amount" not in rejected.stderr):
        raise AssertionError(f"Expected valid JSON to fail decimal extraction: {rejected!r}")
    print("Bad contract: JSON_VALID=1, JSON_TABLE rejected fee_amount with ERROR 3666 (2203F)")


def main():
    container = "mcl-mysql-json-fees-" + uuid4().hex[:12]
    password = secrets.token_hex(16)
    server_env = dict(os.environ, MYSQL_ROOT_PASSWORD=secrets.token_hex(16),
                      MYSQL_PASSWORD=password)
    try:
        started = subprocess.run([
            "docker", "run", "--detach", "--name", container, "--network", "none",
            "--env", "MYSQL_ROOT_PASSWORD", "--env", "MYSQL_DATABASE=shipment_lab",
            "--env", "MYSQL_USER=shipment_lab", "--env", "MYSQL_PASSWORD",
            IMAGE, "--bind-address=127.0.0.1", "--skip-log-bin",
        ], capture_output=True, text=True, timeout=240, env=server_env)
        if started.returncode:
            raise RuntimeError(started.stderr.strip())
        command = [
            "docker", "exec", "-i", "--env", "MYSQL_PWD", container, "mysql",
            "--protocol=TCP", "--get-server-public-key", "--connect-timeout=3",
            "--batch", "--raw", "--skip-column-names", "-h", "127.0.0.1",
            "-u", "shipment_lab", "-D", "shipment_lab",
        ]
        verify(command, password)
    finally:
        subprocess.run(["docker", "rm", "--force", "--volumes", container],
                       capture_output=True, timeout=30)


if __name__ == "__main__":
    main()
