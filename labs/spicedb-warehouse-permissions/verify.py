"""Verify warehouse permissions against a fresh local SpiceDB instance."""

import argparse
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
from secrets import token_hex
from shutil import which
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep


LAB = Path(__file__).resolve().parent
LOOPBACK = "127.0.0.1"
SCHEMA_WRITE = "/v1/schema/write"
RELATIONSHIPS_WRITE = "/v1/relationships/write"
PERMISSIONS_CHECK = "/v1/permissions/check"


def available_ports():
    with socket.socket() as grpc_socket, socket.socket() as http_socket:
        grpc_socket.bind((LOOPBACK, 0))
        http_socket.bind((LOOPBACK, 0))
        return grpc_socket.getsockname()[1], http_socket.getsockname()[1]


class SpiceApi:
    def __init__(self, port, token):
        self.port = port
        self.token = token

    def post(self, path, payload):
        connection = HTTPConnection(LOOPBACK, self.port, timeout=3)
        try:
            connection.request("POST", path, json.dumps(payload), {
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
            })
            response = connection.getresponse()
            body = response.read().decode("utf-8").replace(self.token, "[redacted]")
            return response.status, body
        finally:
            connection.close()

    def call(self, path, payload):
        status, body = self.post(path, payload)
        if status != 200:
            raise RuntimeError(f"SpiceDB {path} returned HTTP {status}: {body}")
        return json.loads(body)


def load_schema(api, server, log):
    schema = (LAB / "warehouse.zed").read_text(encoding="utf-8")
    deadline = monotonic() + 12
    while monotonic() < deadline and server.poll() is None:
        try:
            return api.call(SCHEMA_WRITE, {"schema": schema})
        except (OSError, HTTPException):
            sleep(0.15)
    detail = log.read_text(encoding="utf-8").replace(api.token, "[redacted]")
    raise RuntimeError(f"SpiceDB HTTP API did not become ready.\n{detail}")


def object_ref(kind, object_id):
    return {"objectType": kind, "objectId": object_id}


def employee_membership(team, employee):
    return {
        "resource": object_ref("team", team),
        "relation": "member",
        "subject": {"object": object_ref("employee", employee)},
    }


def warehouse_team(warehouse, role, team):
    return {
        "resource": object_ref("warehouse", warehouse),
        "relation": role,
        "subject": {"object": object_ref("team", team), "optionalRelation": "member"},
    }


def write_relationships(api, operation, relationships):
    result = api.call(RELATIONSHIPS_WRITE, {
        "updates": [{"operation": operation, "relationship": relationship} for relationship in relationships],
    })
    token = result.get("writtenAt", {}).get("token")
    if not token:
        raise AssertionError("SpiceDB did not return a write revision")
    return token


def check(api, employee, warehouse, permission, permitted):
    result = api.call(PERMISSIONS_CHECK, {
        "consistency": {"fullyConsistent": True},
        "resource": object_ref("warehouse", warehouse),
        "permission": permission,
        "subject": {"object": object_ref("employee", employee)},
    })
    expected = "PERMISSIONSHIP_HAS_PERMISSION" if permitted else "PERMISSIONSHIP_NO_PERMISSION"
    actual = result.get("permissionship")
    if actual != expected:
        raise AssertionError(f"{employee} {warehouse} {permission}: expected {expected}, got {actual}")
    print(f"{employee} {warehouse} {permission} -> {'ALLOW' if permitted else 'DENY'}")


def verify(api):
    manager_membership = employee_membership("east-managers", "manager-102")
    granted = write_relationships(api, "OPERATION_CREATE", [
        employee_membership("east-readers", "reader-101"),
        manager_membership,
        employee_membership("west-managers", "manager-103"),
        warehouse_team("east", "reader", "east-readers"),
        warehouse_team("east", "manager", "east-managers"),
        warehouse_team("west", "manager", "west-managers"),
    ])

    check(api, "reader-101", "east", "view", True)
    check(api, "reader-101", "east", "write", False)
    check(api, "manager-102", "east", "view", True)
    check(api, "manager-102", "east", "write", True)
    check(api, "reader-101", "west", "view", False)
    check(api, "manager-102", "west", "write", False)
    check(api, "manager-103", "west", "write", True)

    revoked = write_relationships(api, "OPERATION_DELETE", [manager_membership])
    if revoked == granted:
        raise AssertionError("Revocation did not advance the write revision")
    print("Removed manager-102 from team:east-managers; rechecking fully consistently")
    check(api, "manager-102", "east", "view", False)
    check(api, "manager-102", "east", "write", False)
    check(api, "reader-101", "east", "view", True)


def stop(server):
    if server.poll() is not None:
        return
    server.terminate()
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="spicedb", help="Path to the SpiceDB executable")
    args = parser.parse_args()
    binary = which(args.binary)
    if not binary:
        parser.error("SpiceDB executable was not found")
    binary = str(Path(binary).resolve())
    print(subprocess.check_output([binary, "version"], text=True, timeout=5).strip())
    grpc_port, http_port = available_ports()
    key = token_hex(24)
    with TemporaryDirectory(prefix="spicedb-warehouse-") as path:
        log = Path(path) / "spicedb.log"
        command = [binary, "serve", "--datastore-engine=memory", f"--grpc-addr={LOOPBACK}:{grpc_port}",
                   "--http-enabled", f"--http-addr={LOOPBACK}:{http_port}", "--metrics-enabled=false",
                   "--telemetry-endpoint="]
        environment = {"HOME": path, "TMPDIR": path, "GOMAXPROCS": "2", "SPICEDB_GRPC_PRESHARED_KEY": key}
        with log.open("w", encoding="utf-8") as stream:
            server = subprocess.Popen(command, cwd=path, env=environment, stdout=stream, stderr=subprocess.STDOUT)
        try:
            api = SpiceApi(http_port, key)
            load_schema(api, server, log)
            verify(api)
        finally:
            stop(server)


if __name__ == "__main__":
    main()
