"""Verify ProxySQL backend multiplexing for two MySQL clients."""

from contextlib import ExitStack, contextmanager
from pathlib import Path
from select import select
import subprocess
import time
from uuid import uuid4


MYSQL = "mysql:8.4.13@sha256:8c233bad33d520a7aae1c1e619c3a9775f4a1ba2d463d692fada04ec7f40be00"
PROXYSQL = "proxysql/proxysql:3.0.13@sha256:47b19a57ab09a6d7b22645d43f4394d9d69aa707bb0b3d9c7116323044a80c8f"
READ_ORDER = "SELECT status FROM shipment_jobs WHERE order_id=101"
READ_ORDER_WITH_ID = "SELECT CONNECTION_ID(), status FROM shipment_jobs WHERE order_id=101"


def docker(*args, timeout=10, check=True):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result


def mysql_args(container, endpoint):
    host, port, user, password, database = {
        "direct": ("127.0.0.1", "3306", "order_app", "proxysql-lab-only", "orders"),
        "proxy": ("proxy", "6033", "order_app", "proxysql-lab-only", "orders"),
        "admin": ("proxy", "6032", "lab_admin", "proxysql-lab-admin", "stats"),
    }[endpoint]
    return [
        "docker", "exec", "-i", "-e", f"MYSQL_PWD={password}", container,
        "mysql", "--protocol=TCP", "--ssl-mode=DISABLED", "--get-server-public-key",
        "--batch", "--raw", "--skip-column-names", "--unbuffered", "--skip-reconnect",
        "--connect-timeout=3", "-h", host, "-P", port, "-u", user, "-D", database,
    ]


def query(container, endpoint, sql, *, check=True):
    result = subprocess.run(
        [*mysql_args(container, endpoint), "-e", sql],
        capture_output=True, text=True, timeout=8,
    )
    if result.returncode:
        if check:
            raise RuntimeError(result.stderr.strip())
        return None
    return result.stdout.strip()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def wait_for(probe, description, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(0.12)
    raise AssertionError(f"Timed out waiting for {description}")


@contextmanager
def client(container):
    with subprocess.Popen(
        mysql_args(container, "proxy"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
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
    process.stdin.write(sql + ";\n")
    process.stdin.flush()


def read_line(process):
    if not select([process.stdout], [], [], 8)[0]:
        raise TimeoutError("MySQL client did not return a row in 8 seconds")
    line = process.stdout.readline().strip()
    require(bool(line), "MySQL client closed without returning a row")
    return line


def pending_lookup(mysql):
    return query(mysql, "admin", "SELECT COUNT(*) FROM stats_mysql_processlist "
                 "WHERE user='order_app' AND command='Connect' AND srv_host IS NULL") == "1"


def verify(mysql):
    query(mysql, "direct", "CREATE TABLE shipment_jobs (order_id INT PRIMARY KEY, status VARCHAR(12) NOT NULL); "
          "INSERT INTO shipment_jobs VALUES (101, 'PENDING')")
    with client(mysql) as a, client(mysql) as b:
        for session in (a, b):
            send(session, "SELECT 1")
            require(read_line(session) == "1", "Client startup query failed")

        send(a, "START TRANSACTION; UPDATE shipment_jobs SET status='READY' WHERE order_id=101")
        send(a, READ_ORDER_WITH_ID)
        original = read_line(a)
        backend, status = original.split("\t")
        require(backend.isdecimal() and status == "READY", f"Unexpected result in A: {original}")

        require(query(mysql, "direct", READ_ORDER) == "PENDING", "A's change was visible before commit")
        send(b, READ_ORDER_WITH_ID)
        wait_for(lambda: pending_lookup(mysql), "B's lookup in ProxySQL")
        pool = query(mysql, "admin", "SELECT ConnUsed, ConnFree, ConnOK FROM stats_mysql_connection_pool "
                     "WHERE hostgroup=10 AND srv_host='mysql'")
        require(pool == "1\t0\t1", f"Expected only one established backend, currently in use: {pool}")
        require(not select([b.stdout], [], [], 0)[0], "B returned while A held the sole backend")
        print(f"A holds MySQL connection {backend} (ConnUsed=1, ConnFree=0). "
              "B is waiting. Direct observer sees PENDING.")

        send(a, READ_ORDER_WITH_ID)
        require(read_line(a) == original, "A lost its backend or uncommitted status")
        send(a, "COMMIT")
        result = read_line(b)
        require(result == original, f"B returned {result!r}; expected {original!r}")
        require(a.poll() is None, "A disconnected before B reused the backend")
        require(query(mysql, "direct", READ_ORDER) == "READY", "A's update was not committed")
        print(f"A remains connected. B reused MySQL connection {backend} and read committed READY.")


def run():
    name = "proxysql-lab-" + uuid4().hex[:12]
    mysql, proxy = f"{name}-mysql", f"{name}-proxy"
    config = Path(__file__).resolve().with_name("proxysql.cnf")
    with ExitStack() as cleanup:
        docker("network", "create", "--internal", name)
        cleanup.callback(docker, "network", "rm", name, check=False)
        cleanup.callback(docker, "rm", "-fv", mysql, check=False)
        docker("run", "-d", "--name", mysql, "--network", name, "--network-alias", "mysql",
               "-e", "MYSQL_RANDOM_ROOT_PASSWORD=yes", "-e", "MYSQL_DATABASE=orders",
               "-e", "MYSQL_USER=order_app", "-e", "MYSQL_PASSWORD=proxysql-lab-only", MYSQL,
               timeout=180)
        wait_for(lambda: query(mysql, "direct", "SELECT 1", check=False), "MySQL TCP readiness", timeout=45)
        cleanup.callback(docker, "rm", "-fv", proxy, check=False)
        docker("create", "--name", proxy, "--network", name, "--network-alias", "proxy",
               "--entrypoint", "/usr/bin/proxysql", PROXYSQL,
               "-f", "--initial", "-c", "/etc/proxysql.cnf", timeout=180)
        docker("cp", str(config), f"{proxy}:/etc/proxysql.cnf")
        docker("start", proxy)
        try:
            version = wait_for(lambda: query(mysql, "admin", "SELECT @@version", check=False), "ProxySQL admin")
            print("ProxySQL", version)
            print("MySQL", query(mysql, "direct", "SELECT VERSION()"))
            verify(mysql)
        except Exception:
            logs = docker("logs", "--tail", "18", proxy, check=False)
            print((logs.stdout + logs.stderr).strip())
            raise


if __name__ == "__main__":
    run()
