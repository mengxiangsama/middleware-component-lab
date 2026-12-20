"""Exercise the existing 22.8 labs with a local Docker image, without exposing a port."""
import argparse
from pathlib import Path
import signal
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(1, str(HERE.parent / "clickhouse-visit-pv-uv"))
from verify_docker import Client, verify
from verify_server import terminate


class SnapshotClient(Client):
    def query(self, sql, format=None, params=None):
        header, separator, rows = sql.partition("\n")
        if header.startswith("INSERT INTO ") and header.endswith(" FORMAT TabSeparated") and separator:
            # Send the batch over stdin, not as one large command-line argument.
            subprocess.run(["docker", "exec", "-i", self.container, "clickhouse-client",
                            "--host=127.0.0.1", "--max_threads=2", "--query", header],
                           input=rows.encode(), check=True, capture_output=True, timeout=30)
            return ""
        return super().query(sql, format, params)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to keep checks enabled")
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, terminate)
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--snapshot", action="store_true")
    mode.add_argument("--source-policy", action="store_true")
    args = parser.parse_args()
    if args.snapshot:
        from verify_snapshot import exercise
    elif args.source_policy:
        from verify_source_policy import exercise
    else:
        from verify import exercise
    verify(lambda db: exercise(SnapshotClient(db.container)))
