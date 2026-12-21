"""Two real ClickHouse servers on a single isolated container's loopback."""
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clickhouse-visit-pv-uv"))
from verify_docker import docker, verify
from verify_merge import check_merge
from verify_server import terminate
from verify_shards import run, server_config


class Coordinator:
    def __init__(self, container, *, threads=2, options=()):
        self.container = container
        self.threads = threads
        self.options = options

    def query(self, sql, format=None, params=None):
        args = ["exec", self.container, "clickhouse-client", "--host=127.0.0.1", "--port=19000",
                f"--max_threads={self.threads}", "--output_format_json_quote_64bit_integers=0", *self.options]
        if format:
            args.append(f"--format={format}")
        args.extend(f"--param_{key}={value}" for key, value in (params or {}).items())
        return docker(*args, "--query", sql)


def exercise(right):
    # The existing server is the second shard. The coordinator uses its own data path.
    cid = right.container
    work = "/var/lib/clickhouse/fixture-left"
    users, config = server_config(work, 18123, 19000, (19000, 9000))
    docker("exec", cid, "sh", "-ec",
           'mkdir "$1"; printf "%s" "$2" > "$1/users.xml"; printf "%s" "$3" > "$1/config.xml"',
           "setup", work, users, config)
    docker("exec", "-d", "-w", work, "-e", "CLICKHOUSE_WATCHDOG_ENABLE=0", cid,
           "sh", "-ec", "exec clickhouse server --config-file config.xml > server.log 2>&1")
    left = Coordinator(cid)
    for _ in range(40):
        try:
            version = left.query("SELECT version()")
            break
        except subprocess.CalledProcessError:
            time.sleep(.25)
    else:
        raise RuntimeError("coordinator did not start")
    assert version == right.query("SELECT version()")
    assert left.query("SELECT serverUUID()") != right.query("SELECT serverUUID()")
    print(f"two servers {version}, native loopback, no published ports")
    run(left, right)
    check_merge(left, right)
    if sys.argv[1:] == ["--repair"]:
        from verify_repair import check_repair
        check_repair(left, right)
    elif sys.argv[1:] == ["--limits"]:
        from verify_limits import check_limits
        check_limits(left, right)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--repair"], ["--limits"]):
        raise SystemExit("usage: verify_container.py [--repair|--limits]")
    if not __debug__:
        raise SystemExit("run without -O to keep checks enabled")
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, terminate)
    verify(exercise)
