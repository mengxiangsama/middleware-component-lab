"""Use fresh local MySQL containers for both interpreter modes."""
import json
from pathlib import Path
import subprocess
import sys

LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(LAB.parents[1] / "scripts"))
sys.path.insert(0, str(LAB.parent / "mysql-commission-settlement"))

from lab_mysql_docker import run


def suite(config):
    from contextlib import closing
    import pymysql
    import bounded_scan
    import parallel_close
    import release_checks
    import retry_scan
    import run_lab

    with closing(pymysql.connect(**config)) as db:
        version = run_lab.read(db, "SELECT VERSION()")[0][0]
        if not version.startswith("8.4."):
            raise RuntimeError("expected MySQL 8.4")
    print(f"mode={sys.flags.optimize}, MySQL {version}", flush=True)
    for example in (run_lab, bounded_scan, retry_scan, parallel_close):
        example.run(config, None, expected_version=version)
    release_checks.run(config)


def optimized(config):
    # Keep the Docker controller unoptimized. Pass its ephemeral connection
    # settings over a private pipe, never in command arguments or a file.
    subprocess.run(
        [sys.executable, "-O", "-B", "-c",
         "import json, sys, verify_docker; verify_docker.suite(json.load(sys.stdin))"],
        input=json.dumps(config), text=True, check=True, timeout=90, cwd=LAB,
    )


if __name__ == "__main__":
    for exercise in (suite, optimized):
        run("mysql-timeout", exercise)
