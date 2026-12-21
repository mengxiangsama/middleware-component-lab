"""Run the address tests against an isolated local MySQL 8.4.13 image."""
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mysql-commission-settlement"))

import pymysql

import check
import verify_bounded
import verify_sweep
from verify import interrupt


IMAGE = "mysql@sha256:2eefa37102820b382a2655dd5f0d3c237dc9e7101881cf8606f0552b134676ac"


def cli(*args, env=None):
    return subprocess.run(["docker", *args], env=env, capture_output=True,
                          text=True, check=True, timeout=25).stdout.strip()


def run():
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    host = os.environ.get("DOCKER_HOST") or cli(
        "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not host.startswith("unix://") or not Path(host[7:]).is_socket():
        raise SystemExit("A local Docker socket is required")

    def docker(*args, **kwargs):
        return cli("--host", host, *args, **kwargs)

    image = docker("image", "inspect", "--format", "{{.Id}}", IMAGE)
    name = "address-sweep-" + secrets.token_hex(12)
    password = secrets.token_hex(24)
    try:
        cid = docker("create", "--pull=never", "--name", name, "--label", "address-test=" + name,
                     "--log-driver=none", "--tmpfs", "/var/lib/mysql", "-p", "127.0.0.1::3306",
                     "-e", "MYSQL_ROOT_PASSWORD", image, "--mysqlx=OFF", "--performance-schema=ON",
                     env=dict(os.environ, MYSQL_ROOT_PASSWORD=password))
        print("created", name, cid, flush=True)
        docker("start", cid)
        binding, = json.loads(docker("inspect", "--format",
                                     '{{json (index .NetworkSettings.Ports "3306/tcp")}}', cid))
        if binding["HostIp"] != "127.0.0.1":
            raise RuntimeError("unexpected port binding")
        deadline = time.monotonic() + 50
        while docker("exec", cid, "cat", "/proc/1/comm") != "mysqld":
            if time.monotonic() >= deadline:
                raise TimeoutError("MySQL did not finish initialization")
            time.sleep(0.3)
        ca = docker("exec", cid, "cat", "/var/lib/mysql/ca.pem")
        with TemporaryDirectory() as directory:
            cert = Path(directory) / "ca.pem"
            cert.write_text(ca + "\n", encoding="ascii")
            cfg = dict(host="127.0.0.1", port=int(binding["HostPort"]), user="root",
                       password=password, autocommit=True, ssl_ca=str(cert), ssl_verify_cert=True,
                       connect_timeout=2, read_timeout=10, write_timeout=10)
            while True:
                try:
                    with closing(pymysql.connect(**cfg)):
                        break
                except pymysql.err.OperationalError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.2)
            check.exercise(cfg, None, expected_version="8.4.13")
            verify_sweep.exercise(cfg, None, expected_version="8.4.13")
            verify_bounded.exercise(cfg)
    finally:
        # A cancelled create may not have returned its ID. Require both unique name and label.
        owned = docker("ps", "-aq", "--no-trunc", "--filter", "label=address-test=" + name,
                       "--filter", "name=^/" + name + "$")
        if owned:
            if docker("inspect", "--format", "{{.Name}}", owned) != "/" + name:
                raise RuntimeError("Unexpected name, check ownership before cleanup")
            docker("rm", "-f", owned)
            print("removed", name)


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    run()
