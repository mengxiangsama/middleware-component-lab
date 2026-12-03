"""Verify OpenBao lease issuance and revocation in an isolated PostgreSQL fixture."""

from contextlib import ExitStack
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
from secrets import token_hex
from select import select
import subprocess
from time import monotonic, sleep
from uuid import uuid4


LAB = Path(__file__).resolve().parent
POSTGRES_IMAGE = "postgres:17.12-alpine3.24@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73"
OPENBAO_IMAGE = "openbao/openbao:2.7.3@sha256:ba4b133eb9586630024e71a617e66f37f29cc3534cdd46a6233e098ceded8dc9"
SELECT_STATUS = "SELECT status FROM inventory.shipments WHERE order_id = 101;\n"


def require(condition, explanation):
    if not condition:
        raise AssertionError(explanation)


def run(args, *, data=None, env=None, timeout=15):
    try:
        return subprocess.run(args, input=data, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{args[0]} command did not finish within {timeout}s") from None


def docker(*args, env=None, timeout=15):
    result = run(["docker", *args], env=env, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Docker {args[0]} failed with exit {result.returncode}")
    return result.stdout.strip()


def psql(container, username):
    return [
        "docker", "exec", "-i", container, "sh", "-c",
        'IFS= read -r PGPASSWORD; export PGPASSWORD; export LC_ALL=C PGCONNECT_TIMEOUT=3; '
        'exec psql --no-password -XqAt -h 127.0.0.1 -U "$1" -d shipment '
        '--set=ON_ERROR_STOP=1 --set=VERBOSITY=verbose',
        "psql-session", username,
    ]


def query(container, username, password, sql):
    return run(psql(container, username), data=password + "\n" + sql)


def wait_for(probe, explanation, duration=40):
    deadline = monotonic() + duration
    while monotonic() < deadline:
        result = probe()
        if result:
            return result
        sleep(0.25)
    raise RuntimeError(explanation)


def request(port, method, path, *, token=None, body=None, expected=(200, 204)):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Vault-Token"] = token
    conn = HTTPConnection("127.0.0.1", port, timeout=7)
    try:
        conn.request(method, "/v1/" + path, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        payload = response.read()
        require(response.status in expected, f"OpenBao {method} {path} returned HTTP {response.status}")
        return json.loads(payload) if payload else None
    finally:
        conn.close()


def startup_version(port):
    try:
        result = request(port, "GET", "sys/health", expected=(501,))
    except (OSError, HTTPException):
        return None
    return result.get("version")


def configure(port, issuer_password):
    init = request(port, "PUT", "sys/init", body={"secret_shares": 1, "secret_threshold": 1})
    unsealed = request(port, "PUT", "sys/unseal", body={"key": init["keys_base64"][0]})
    require(not unsealed["sealed"], "OpenBao is still sealed")
    admin_token = init["root_token"]
    request(port, "POST", "sys/mounts/database", token=admin_token, body={"type": "database"})
    request(port, "POST", "database/config/shipments", token=admin_token, body={
        "plugin_name": "postgresql-database-plugin",
        "allowed_roles": ["shipment-read"],
        "connection_url": "postgresql://{{username}}:{{password}}@postgres:5432/shipment?sslmode=disable",
        "username": "bao_issuer",
        "password": issuer_password,
        "password_authentication": "scram-sha-256",
    })
    request(port, "POST", "database/roles/shipment-read", token=admin_token, body={
        "db_name": "shipments",
        "creation_statements": [
            'CREATE ROLE "{{name}}" LOGIN PASSWORD \'{{password}}\' VALID UNTIL \'{{expiration}}\' IN ROLE shipment_reader;',
        ],
        "revocation_statements": ['DROP ROLE IF EXISTS "{{name}}";'],
        "default_ttl": "60s",
        "max_ttl": "120s",
    })
    request(port, "PUT", "sys/policies/acl/shipment-app", token=admin_token, body={
        "policy": (LAB / "application.hcl").read_text(),
    })
    app_auth = request(port, "POST", "auth/token/create", token=admin_token, body={
        "policies": ["shipment-app"],
        "no_default_policy": True,
        "ttl": "120s",
    })
    return admin_token, app_auth["auth"]["client_token"]


def read_session_value(session, sql):
    session.stdin.write(sql)
    session.stdin.flush()
    ready, _, _ = select([session.stdout], [], [], 8)
    require(bool(ready), "An existing PostgreSQL session did not return a row")
    return session.stdout.readline().strip()


def prove_revocation(port, pg, admin_token, admin_password, lease):
    username, password = lease["data"]["username"], lease["data"]["password"]
    expires_at = monotonic() + lease["lease_duration"]
    with subprocess.Popen(psql(pg, username), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as session:
        try:
            require(read_session_value(session, password + "\n" + SELECT_STATUS) == "READY",
                    "The issued credential could not read the shipment")
            print("Issued PostgreSQL credential read shipment 101 as READY.")

            wrong_password = query(pg, username, token_hex(24), SELECT_STATUS)
            require(wrong_password.returncode != 0 and "password authentication failed" in wrong_password.stderr,
                    "The PostgreSQL fixture did not require a valid password")
            print("PostgreSQL rejected an incorrect password while the role was active.")

            denied_write = query(pg, username, password,
                                 "UPDATE inventory.shipments SET status = 'SHIPPED' WHERE order_id = 101;\n")
            require(denied_write.returncode != 0 and "42501" in denied_write.stderr
                    and "permission denied for table shipments" in denied_write.stderr,
                    "The reader role did not fail the UPDATE with insufficient privilege")
            print("The same role's UPDATE was rejected with SQLSTATE 42501.")

            require(monotonic() < expires_at, "The credential expired before the explicit revocation test")
            request(port, "POST", "sys/leases/revoke", token=admin_token,
                    body={"lease_id": lease["lease_id"], "sync": True})
            fresh = query(pg, username, password, SELECT_STATUS)
            require(fresh.returncode != 0 and "password authentication failed" in fresh.stderr,
                    "A fresh connection using the revoked credential was not rejected by PostgreSQL authentication")

            username_literal = "'" + username.replace("'", "''") + "'"
            role_check = query(pg, "postgres", admin_password,
                               f"SELECT COUNT(*) FROM pg_roles WHERE rolname = {username_literal};\n")
            require(role_check.returncode == 0 and role_check.stdout.strip() == "0",
                    "PostgreSQL still has the leased role")
            unchanged = query(pg, "postgres", admin_password, SELECT_STATUS)
            require(unchanged.returncode == 0 and unchanged.stdout.strip() == "READY",
                    "The shipment status changed despite the denied update")
            require(read_session_value(session, "SELECT 1;\n") == "1",
                    "The already-open connection behaved differently from the fixture's DROP ROLE revocation")
            print("Synchronous revoke removed the PostgreSQL role, refused fresh authentication and left the shipment READY.")
            print("The earlier connection still answered SELECT 1.")
        finally:
            session.stdin.close()
            try:
                session.wait(timeout=5)
            except subprocess.TimeoutExpired:
                session.kill()
                session.wait()


def main():
    prefix = "mcl-openbao-pg-" + uuid4().hex[:10]
    pg, bao = prefix + "-pg", prefix + "-bao"
    admin_password, issuer_password = token_hex(24), token_hex(24)
    configuration = {
        "storage": {"inmem": {}},
        "listener": {"tcp": {"address": "0.0.0.0:8200", "tls_disable": True}},
        "disable_mlock": True,
    }
    with ExitStack() as cleanup:
        docker("network", "create", prefix)
        cleanup.callback(run, ["docker", "network", "rm", prefix])
        cleanup.callback(run, ["docker", "rm", "-fv", pg])
        docker("run", "-d", "--name", pg, "--network", prefix, "--network-alias", "postgres",
               "--log-driver", "none", "-e", "POSTGRES_DB=shipment",
               "-e", "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256",
               "-e", "POSTGRES_PASSWORD", POSTGRES_IMAGE,
               env={**os.environ, "POSTGRES_PASSWORD": admin_password}, timeout=180)

        def pg_version():
            version = query(pg, "postgres", admin_password, "SHOW server_version;\n")
            return version.stdout.strip() if version.returncode == 0 else None

        version = wait_for(pg_version, "PostgreSQL did not become ready")
        bootstrap = (LAB / "setup.sql").read_text().replace("__GENERATED_ISSUER_PASSWORD__", issuer_password)
        require(query(pg, "postgres", admin_password, bootstrap).returncode == 0,
                "Could not create the PostgreSQL fixture")
        cleanup.callback(run, ["docker", "rm", "-fv", bao])
        docker("run", "-d", "--name", bao, "--network", prefix, "--log-driver", "none",
               "-p", "127.0.0.1::8200", "-e", "BAO_LOCAL_CONFIG=" + json.dumps(configuration),
               OPENBAO_IMAGE, "server", timeout=180)
        binding = docker("port", bao, "8200/tcp")
        require(binding.startswith("127.0.0.1:"), "OpenBao was not published to loopback")
        port = int(binding.split(":")[1])
        bao_version = wait_for(lambda: startup_version(port), "OpenBao did not become ready")
        print(f"OpenBao {bao_version} and PostgreSQL {version}")
        admin_token, app_token = configure(port, issuer_password)
        request(port, "GET", "database/config/shipments", token=app_token, expected=(403,))
        lease = request(port, "GET", "database/creds/shipment-read", token=app_token)
        require(lease["lease_id"].startswith("database/creds/shipment-read/")
                and lease["renewable"] and 0 < lease["lease_duration"] <= 60,
                "OpenBao did not return a renewable short-lived database lease")
        print(f"Application token could issue a {lease['lease_duration']}s lease. Configuration read returned HTTP 403.")
        prove_revocation(port, pg, admin_token, admin_password, lease)


if __name__ == "__main__":
    main()
