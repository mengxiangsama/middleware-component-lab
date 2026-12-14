"""Run the 22.8 visit checks on an existing local Docker image without published ports."""
import json
import os
import signal
import subprocess
import sys
import time
import uuid

from verify_server import terminate, verify_visit


IMAGE = "clickhouse/clickhouse-server:22.8"


def docker(*args, timeout=25):
    return subprocess.run(["docker", *args], check=True, text=True, timeout=timeout,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


class Client:
    def __init__(self, container):
        self.container = container

    def query(self, sql, format=None, params=None):
        args = ["exec", self.container, "clickhouse-client", "--host=127.0.0.1",
                "--max_threads=2", "--output_format_json_quote_64bit_integers=0"]
        if format:
            args.append(f"--format={format}")
        args.extend(f"--param_{key}={value}" for key, value in (params or {}).items())
        return docker(*args, "--query", sql)


def verify(exercise):
    if os.getenv("DOCKER_HOST") or not docker(
            "context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith("unix://"):
        raise SystemExit("a local Docker context with a Unix socket is required")
    image = docker("image", "inspect", "--format", "{{.Id}}", IMAGE)
    name = "visit-check-" + uuid.uuid4().hex
    cid = None
    try:
        cid = docker("create", "--name", name, "--label", f"visit.check={name}",
                     "--pull=never", "--network=none", "--user=clickhouse",
                     "--tmpfs", "/var/lib/clickhouse:mode=1777",
                     "--tmpfs", "/var/log/clickhouse-server:mode=1777", image)
        print(f"created {name} {cid}", flush=True)
        info = json.loads(docker("inspect", cid))[0]
        assert info["Image"] == image and info["HostConfig"]["NetworkMode"] == "none"
        assert not info["HostConfig"]["PortBindings"]
        assert all(m["Type"] == "tmpfs" for m in info["Mounts"])
        docker("start", cid)
        db = Client(cid)
        for _ in range(40):
            try:
                version = db.query("SELECT version()")
                break
            except subprocess.CalledProcessError:
                time.sleep(.25)
        else:
            raise RuntimeError("isolated ClickHouse did not start")
        if not version.startswith("22.8."):
            raise RuntimeError("requires 22.8")
        print("ClickHouse Server", version, flush=True)
        exercise(db)
    finally:
        # If create lost its reply, identify this invocation by its unique private label.
        if not cid:
            cid = docker("ps", "-a", "--no-trunc", "--filter", f"label=visit.check={name}",
                         "--format", "{{.ID}}")
        if cid:
            info = json.loads(docker("container", "inspect", cid))[0]
            if (info["Id"] != cid or info["Name"] != "/" + name or info["Image"] != image
                    or info["Config"]["Labels"].get("visit.check") != name):
                raise RuntimeError("container identity changed; refusing removal")
            if info["State"]["Running"]:
                docker("stop", "--time=12", cid)
            docker("rm", cid)
            print(f"removed {name} {cid}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep checks enabled")
    signal.signal(signal.SIGTERM, terminate)
    if sys.argv[1:] == ["--revision"]:
        from verify_revision import exercise
    elif sys.argv[1:] == ["--function-scope"]:
        from verify_function_scope import exercise
    elif sys.argv[1:] == ["--publication"]:
        from verify_publication import exercise
    elif sys.argv[1:] == ["--coverage"]:
        from verify_coverage import exercise
    elif not sys.argv[1:]:
        exercise = verify_visit
    else:
        raise SystemExit("usage: verify_docker.py [--revision | --function-scope | --publication | --coverage]")
    verify(exercise)
