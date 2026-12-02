"""Verify PostgreSQL transaction pooling with two long-lived clients."""

from contextlib import ExitStack, contextmanager
import csv
from io import StringIO
from pathlib import Path
from select import select
import subprocess
import time
from uuid import uuid4


POSTGRES = "postgres:17.12-alpine3.24@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73"
PASSWORD = "pgbouncer-lab-only"
READ_ORDER = "SELECT status FROM shipment_jobs WHERE order_id = 101"
READ_ORDER_WITH_PID = "SELECT pg_backend_pid(), status FROM shipment_jobs WHERE order_id = 101;"


def docker(*args, timeout=20, check=True):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result


def psql_args(postgres, *, direct=False, admin=False):
    host, port = ("127.0.0.1", "5432") if direct else ("pool", "6432")
    return [
        "docker", "exec", "-i", "-e", f"PGPASSWORD={PASSWORD}", "-e", "PGCONNECT_TIMEOUT=3",
        postgres, "psql", "-Xq", "-w", "--set=ON_ERROR_STOP=1",
        "-h", host, "-p", port, "-U", "order_app", "-d", "pgbouncer" if admin else "orders",
    ]


def query(postgres, sql, *, direct=False, admin=False):
    result = subprocess.run(
        [*psql_args(postgres, direct=direct, admin=admin), "--csv" if admin else "-At", "-c", sql],
        capture_output=True, text=True, check=True, timeout=8,
    )
    return result.stdout.strip()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def wait_for(probe, description, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for {description}")


@contextmanager
def client(postgres):
    with subprocess.Popen(
        [*psql_args(postgres), "-At"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.stdin.close()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def send(process, sql):
    process.stdin.write(sql + "\n")
    process.stdin.flush()


def read_line(process):
    if not select([process.stdout], [], [], 8)[0]:
        raise TimeoutError("psql did not return a row in 8 seconds")
    line = process.stdout.readline().strip()
    require(bool(line), "psql closed without returning a row")
    return line


def waiting_pool(postgres):
    pools = csv.DictReader(StringIO(query(postgres, "SHOW POOLS", admin=True)))
    return next(
        (row for row in pools if row["database"] == "orders" and row["user"] == "order_app"
         and row["cl_waiting"] == "1" and row["sv_active"] == "1"),
        None,
    )


def verify(postgres):
    query(postgres, "CREATE TABLE shipment_jobs (order_id integer PRIMARY KEY, status text NOT NULL); "
          "INSERT INTO shipment_jobs VALUES (101, 'PENDING');", direct=True)
    with client(postgres) as a, client(postgres) as b:
        for session in (a, b):
            send(session, "SELECT 1;")
            require(read_line(session) == "1", "Client startup query failed")

        send(a, "BEGIN; UPDATE shipment_jobs SET status = 'READY' WHERE order_id = 101; "
             "SELECT pg_backend_pid();")
        pid = read_line(a)
        require(pid.isdecimal(), f"Unexpected backend PID from A: {pid}")

        send(b, READ_ORDER_WITH_PID)
        pool = wait_for(lambda: waiting_pool(postgres), "one queued client and one active backend")
        require(pool["pool_mode"] == "transaction", f"Unexpected pool mode: {pool}")
        require(query(postgres, READ_ORDER, direct=True) == "PENDING",
                "An independent PostgreSQL connection saw an uncommitted update")
        print(f"A holds backend {pid}. B waits (cl_waiting=1, sv_active=1). Observer sees PENDING.")

        send(a, READ_ORDER_WITH_PID)
        require(read_line(a) == f"{pid}|READY", "A did not retain its backend and uncommitted READY status")
        send(a, "COMMIT;")

        result = read_line(b)
        require(result == f"{pid}|READY", f"B expected backend {pid} and READY, got {result}")
        require(a.poll() is None, "A's client disconnected before B reused the backend")
        require(query(postgres, READ_ORDER, direct=True) == "READY", "Order changes were not committed")
        print(f"A remains connected. B reused backend {pid} and read committed status READY.")


def run():
    name = "pgbouncer-lab-" + uuid4().hex[:12]
    image = f"{name}:local"
    postgres, pool = f"{name}-db", f"{name}-pool"
    with ExitStack() as cleanup:
        cleanup.callback(docker, "image", "rm", image, check=False)
        docker("build", "-q", "-t", image, str(Path(__file__).resolve().parent), timeout=600)
        docker("network", "create", "--internal", name)
        cleanup.callback(docker, "network", "rm", name, check=False)
        cleanup.callback(docker, "rm", "-fv", postgres, check=False)
        docker("run", "-d", "--name", postgres, "--network", name, "--network-alias", "postgres",
               "-e", "POSTGRES_DB=orders", "-e", "POSTGRES_USER=order_app",
               "-e", f"POSTGRES_PASSWORD={PASSWORD}", POSTGRES, timeout=120)
        wait_for(
            lambda: docker("exec", postgres, "pg_isready", "-h", "127.0.0.1", "-d", "orders", "-U", "order_app",
                           check=False).returncode == 0,
            "PostgreSQL TCP listener", timeout=35,
        )
        cleanup.callback(docker, "rm", "-fv", pool, check=False)
        docker("run", "-d", "--name", pool, "--network", name, "--network-alias", "pool", image)
        try:
            def pool_version():
                try:
                    return query(postgres, "SHOW VERSION", admin=True)
                except subprocess.CalledProcessError:
                    return None

            version = wait_for(pool_version, "PgBouncer admin console")
            print(version.splitlines()[-1])
            print("PostgreSQL", query(postgres, "SHOW server_version", direct=True))
            verify(postgres)
        except Exception:
            print(docker("logs", "--tail", "15", pool, check=False).stderr.strip())
            raise


if __name__ == "__main__":
    run()
