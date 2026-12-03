#!/usr/bin/env python3
import secrets
import subprocess
import time
from pathlib import Path

IMAGE = "postgres:19.0-alpine3.24@sha256:cac45fb483caee3668946088a1c0532db89d5285c28dbfeac889b4068296e06f"
DATABASE = "rls_lab"
SETUP_SQL = Path(__file__).with_name("setup.sql")
QUERY_ORDERS = "SELECT shop_id, order_id, status FROM shipment.orders ORDER BY order_id;"
QUERY_ROLE = """
SELECT current_user, session_user, r.rolsuper, r.rolbypassrls,
       row_security_active('shipment.orders'::regclass), pg_get_userbyid(c.relowner),
       pg_has_role(current_user, c.relowner, 'MEMBER'),
       has_table_privilege('shipment.orders', 'TRUNCATE')
FROM pg_roles AS r
JOIN pg_class AS c ON c.oid = 'shipment.orders'::regclass
WHERE r.rolname = current_user;
"""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def docker(*arguments, input_text=None, check=True, timeout=20):
    result = subprocess.run(["docker", *arguments], input=input_text, capture_output=True,
                            text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"docker {arguments[0]} failed: {result.stderr.strip()}")
    return result


def psql(container, role, password, sql, *variables, check=True):
    return docker(
        "exec", "--interactive", "--env", f"PGPASSWORD={password}", container,
        "psql", "-X", "--no-password", "--host=127.0.0.1", "--port=5432",
        "--dbname", DATABASE, "--username", role, "--quiet", "--tuples-only", "--no-align",
        "--set", "ON_ERROR_STOP=1", "--set", "VERBOSITY=verbose", *variables,
        input_text=sql, check=check,
    )


def query(container, role, password, sql):
    return psql(container, role, password, sql).stdout.strip()


def wait_ready(container, admin_password):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        result = psql(container, "postgres", admin_password, "SELECT 1;", check=False)
        if result.returncode == 0 and result.stdout.strip() == "1":
            return
        time.sleep(0.25)
    raise TimeoutError("PostgreSQL did not accept a loopback TCP connection")


def verify(container, passwords):
    password_a = passwords["shop_a"]
    password_b = passwords["shop_b"]
    psql(container, "postgres", passwords["postgres"], SETUP_SQL.read_text(),
         "--set", f"shop_a_password={password_a}", "--set", f"shop_b_password={password_b}")

    for role in ("shop_a", "shop_b"):
        actual = query(container, role, passwords[role], QUERY_ROLE)
        require(actual == f"{role}|{role}|f|f|t|orders_owner|f|f", f"Unexpected scope for {role}: {actual}")

    require(query(container, "shop_a", password_a, QUERY_ORDERS) == "shop_a|101|PAID",
            "Shop A's SELECT must see only its own order")
    require(query(container, "shop_b", password_b, QUERY_ORDERS) == "shop_b|202|PACKED",
            "Shop B's SELECT must see only its own order")

    updated = query(container, "shop_a", password_a, """
        BEGIN;
        UPDATE shipment.orders SET status = 'SHIPPED' RETURNING shop_id, order_id, status;
        COMMIT;
    """)
    require(updated == "shop_a|101|SHIPPED", f"Unexpected rows updated by shop A: {updated}")

    inserted = query(container, "shop_a", password_a, """
        BEGIN;
        INSERT INTO shipment.orders (order_id, shop_id, status)
        VALUES (303, 'shop_a', 'PAID') RETURNING shop_id, order_id, status;
        COMMIT;
    """)
    require(inserted == "shop_a|303|PAID", f"Shop A's own INSERT did not succeed: {inserted}")

    invalid = psql(container, "shop_a", password_a, """
        BEGIN;
        INSERT INTO shipment.orders (order_id, shop_id, status) VALUES (404, 'shop_b', 'PAID');
        COMMIT;
    """, check=False)
    require(invalid.returncode == 3
            and '42501: new row violates row-level security policy for table "orders"' in invalid.stderr,
            f"Expected row-level security rejection with SQLSTATE 42501: {invalid.stderr}")

    require(query(container, "shop_a", password_a, QUERY_ORDERS) == "shop_a|101|SHIPPED\nshop_a|303|PAID",
            "Shop A's final snapshot is incorrect")
    require(query(container, "shop_b", password_b, QUERY_ORDERS) == "shop_b|202|PACKED",
            "Shop B has an unexpected changed or additional order")

    version = query(container, "shop_a", password_a, "SHOW server_version;")
    print(f"PostgreSQL {version} | direct logins shop_a and shop_b, non-owner, RLS active")
    print("Unfiltered SELECT: shop_a=101, shop_b=202")
    print("Unfiltered UPDATE as shop_a: only 101 changed to SHIPPED")
    print("Own INSERT 303 committed; cross-shop INSERT 404 rejected with SQLSTATE 42501")
    print("Final: shop_a=101/SHIPPED,303/PAID; shop_b=202/PACKED")


def run():
    container = "mcl-postgres-rls-" + secrets.token_hex(6)
    passwords = {role: secrets.token_hex(16) for role in ("postgres", "shop_a", "shop_b")}
    try:
        docker("run", "--detach", "--rm", "--pull", "never", "--name", container,
               "--network", "none", "--tmpfs", "/var/lib/postgresql:rw,size=256m",
               "--env", f"POSTGRES_PASSWORD={passwords['postgres']}",
               "--env", f"POSTGRES_DB={DATABASE}",
               "--env", "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256",
               IMAGE, "-c", "listen_addresses=127.0.0.1")
        wait_ready(container, passwords["postgres"])
        verify(container, passwords)
    except Exception:
        logs = docker("logs", "--tail=25", container, check=False)
        if logs.returncode == 0:
            print(logs.stdout + logs.stderr)
        raise
    finally:
        exists = docker("container", "inspect", "--format", "{{.Id}}", container, check=False)
        if exists.returncode == 0:
            docker("stop", "--time", "3", exists.stdout.strip())


if __name__ == "__main__":
    run()
