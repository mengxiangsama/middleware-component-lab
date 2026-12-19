"""Exercise expiry delivery and recovery on real loopback JetStream and MySQL."""
import asyncio
from contextlib import closing
from importlib.metadata import version
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory

LAB = Path(__file__).resolve().parent
sys.path[:0] = [str(LAB.parents[1] / "scripts"), str(LAB.parent / "mysql-order-timeout"),
                str(LAB.parent / "mysql-commission-settlement")]

from lab_mysql_docker import run, stop


def suite(config):
    import pymysql
    import integration
    from nats_runtime import start_nats
    from run_lab import check, read
    import verify_max_deliver
    import verify_wakeup

    signal.signal(signal.SIGTERM, stop)
    broker = Path(os.environ["LAB_NATS_SERVER"]).resolve(strict=True)
    with closing(pymysql.connect(**config)) as db:
        mysql = read(db, "SELECT VERSION()")[0][0]
        check(mysql.startswith("8.4."), "expected MySQL 8.4")
    check(version("nats-py") == "2.13.0" and version("PyMySQL") == "1.1.2")
    print(f"mode={sys.flags.optimize} MySQL {mysql} nats-py 2.13.0", flush=True)
    with TemporaryDirectory(prefix="nats-expiry-") as directory:
        root = Path(directory)
        with start_nats(broker, root / "identity", "identity") as url:
            asyncio.run(verify_wakeup.exercise(url, config, mysql))
        with start_nats(broker, root / "normal", "normal") as url:
            asyncio.run(integration.prove(url, config, expected_version=mysql))
        asyncio.run(integration.prove_restart(broker, config, root / "restart", expected_version=mysql))
        with start_nats(broker, root / "limit", "limit") as url:
            asyncio.run(verify_max_deliver.exercise(url, config, expected_version=mysql))
    check(not root.exists())


def optimized(config):
    # Pass the ephemeral connection only through stdin. Give the child a chance
    # to close JetStream and its store before the controller removes MySQL.
    command = [sys.executable, "-O", "-B", "-c",
               "import json, sys, verify_docker; verify_docker.suite(json.load(sys.stdin))"]
    with subprocess.Popen(command, cwd=LAB, stdin=subprocess.PIPE, text=True) as child:
        try:
            child.communicate(json.dumps(config), timeout=125)
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    child.kill()
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, command)


if __name__ == "__main__":
    if not os.environ.get("LAB_NATS_SERVER"):
        raise SystemExit("Set LAB_NATS_SERVER to the local NATS Server 2.15.3 executable")
    for exercise in (suite, optimized):
        run("nats-expiry", exercise)
