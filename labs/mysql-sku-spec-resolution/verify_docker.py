"""Run only against a fresh local Docker MySQL with an in-memory data directory."""
from contextlib import closing
from importlib.metadata import version
import os
from pathlib import Path
import secrets
import signal
import subprocess
import tempfile
import time

import pymysql

from check import exercise
from check_cart import exercise_cart


def local_docker():
    inspect = subprocess.run(["docker", "context", "inspect", "--format",
                              "{{.Endpoints.docker.Host}}"], check=True,
                             capture_output=True, timeout=10, text=True)
    host = inspect.stdout.strip()
    if not os.getenv("DOCKER_CONTEXT"):
        host = os.getenv("DOCKER_HOST") or host
    if not host.startswith("unix://"):
        raise RuntimeError("Use a local Docker engine on a Unix socket")

    def docker(*args, **extra):
        env = {**os.environ, **extra}
        env.pop("DOCKER_CONTEXT", None)
        env.pop("DOCKER_HOST", None)
        try:
            result = subprocess.run(["docker", "--host", host, *args], env=env, check=True,
                                    capture_output=True, timeout=40, text=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise RuntimeError(f"docker {args[0]} failed") from None
        return result.stdout.strip()

    return docker


def cleanup(docker, name, cid):
    # Creation may have succeeded even if the CLI never returned an ID.
    found = docker("ps", "-a", "--no-trunc", "--filter", f"label=lab.sku-cart={name}",
                   "--format", "{{.ID}} {{.Names}}")
    if not found:
        return
    actual, actual_name = found.split()
    if actual_name != name or (cid and cid != actual):
        raise RuntimeError("Unexpected container identity")
    try:
        docker("stop", "--time", "12", actual)
    finally:
        docker("rm", "-f", actual)
    print("Removed", actual, flush=True)


def stop(*_):
    raise SystemExit("interrupted")


def run():
    if not __debug__:
        raise RuntimeError("Run without -O so the regression assertions execute")
    docker = local_docker()
    image = docker("image", "inspect", "mysql:8.4", "--format", "{{.Id}}")
    name = "sku-cart-" + secrets.token_hex(10)
    password = secrets.token_hex(24)
    label = "lab.sku-cart"
    print("Starting", name, image, flush=True)
    cid = None
    try:
        cid = docker("create", "--pull=never", "--name", name, "--label", f"{label}={name}",
                     "--tmpfs", "/var/lib/mysql", "-p", "127.0.0.1::3306",
                     "-e", "MYSQL_ROOT_PASSWORD", "-e", "MYSQL_ROOT_HOST=%", image,
                     "--mysqlx=OFF", "--require-secure-transport=ON", MYSQL_ROOT_PASSWORD=password)
        docker("start", cid)
        published = docker("port", cid, "3306/tcp")
        addr, port = published.rsplit(":", 1)
        if addr != "127.0.0.1" or not port.isdecimal():
            raise RuntimeError("Expected a single loopback port")
        print("Container", cid, published, "PyMySQL", version("PyMySQL"), flush=True)
        with tempfile.TemporaryDirectory(prefix=name) as tmp:
            ca = Path(tmp) / "ca.pem"
            cfg = dict(host=addr, port=int(port), user="root", password=password,
                       ssl_ca=str(ca), ssl_verify_cert=True, autocommit=True,
                       connect_timeout=2, read_timeout=15, write_timeout=10)
            end = time.monotonic() + 65
            while time.monotonic() < end:
                try:
                    if not ca.exists():
                        cert = docker("exec", cid, "cat", "/var/lib/mysql/ca.pem")
                        if "END CERTIFICATE" not in cert:
                            raise OSError("Missing MySQL CA")
                        ca.write_text(cert + "\n")
                    with closing(pymysql.connect(**cfg)):
                        break
                except (RuntimeError, pymysql.err.OperationalError, OSError):
                    time.sleep(0.5)
            else:
                raise RuntimeError("MySQL did not become ready")
            exercise(cfg, None)
            exercise_cart(cfg)
    finally:
        cleanup(docker, name, cid)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    run()
