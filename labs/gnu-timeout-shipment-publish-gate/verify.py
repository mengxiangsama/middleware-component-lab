from pathlib import Path
import subprocess
import tempfile

REPORTER = """#!/bin/sh
set -eu
trap 'printf "%s\\n" stopped > status; exit 0' TERM
printf 'tracking,units\\n000021,2\\n' > candidate.csv
if [ "$1" = slow ]; then
    while :; do sleep 0.2; done
fi
printf '000042,5\\n' >> candidate.csv
printf 'rows=2;units=7\\n' > receipt
"""
OLD = "tracking,units\n000006,1\n"
PARTIAL = "tracking,units\n000021,2\n"
FULL = PARTIAL + "000042,5\n"


def run(base, preserve, slow):
    base.mkdir()
    (base / "current.csv").write_text(OLD)
    (base / "report.sh").write_text(REPORTER)
    cmd = ["timeout", "--kill-after=1s"]
    if preserve:
        cmd += ["--preserve-status"]
    cmd += ["0.8s", "sh", "report.sh", "slow" if slow else "fast"]
    out = subprocess.run(cmd, cwd=base, capture_output=True, timeout=4, text=True)
    if slow:
        assert (base / "status").read_text() == "stopped\n", out.stderr
        assert not (base / "receipt").exists()
    return out.returncode


def publish(base, status, require_receipt):
    if status != 0:
        return False
    candidate = base / "candidate.csv"
    if require_receipt and (not (base / "receipt").exists() or
                            (base / "receipt").read_text() != "rows=2;units=7\n" or
                            candidate.read_text() != FULL):
        return False
    candidate.replace(base / "current.csv")
    return True


def main():
    print(subprocess.check_output(["timeout", "--version"], text=True, timeout=2).splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="gnu-timeout-shipment-") as tmp:
        for name, preserve, slow, gate, expected_status, expected_publish in (
            ("default-timeout", False, True, True, 124, False),
            ("preserve-status-only", True, True, False, 0, True),
            ("preserve-and-verify", True, True, True, 0, False),
            ("finished", False, False, True, 0, True),
        ):
            base = Path(tmp) / name
            status = run(base, preserve, slow)
            assert status == expected_status
            assert publish(base, status, gate) == expected_publish
            current = (base / "current.csv").read_text()
            expected_file = OLD if not expected_publish else (PARTIAL if slow else FULL)
            assert current == expected_file
            total = sum(int(row.split(",")[1]) for row in current.splitlines()[1:])
            print(name, "exit", status, "publish", expected_publish, "current units", total)


if __name__ == "__main__":
    main()
