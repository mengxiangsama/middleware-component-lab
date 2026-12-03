"""Restore two versions of a synthetic shipment report from a local repository."""

import argparse
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import subprocess
from tempfile import TemporaryDirectory


REPORT_NAME = "shipment-costs.csv"
ORIGINAL = b"shipment_id,cost_cents\nshipment-101,1120\n"
CORRECTED = b"shipment_id,cost_cents\nshipment-101,1345\nshipment-102,890\n"
TAG = "shipment-reports"


def restic(command, environment, *arguments, check=True):
    result = subprocess.run([*command, *arguments], env=environment,
                            capture_output=True, text=True, timeout=45)
    if check and result.returncode != 0:
        raise RuntimeError(f"restic {arguments[0]}: {result.stderr.strip()}")
    return result


def backup(command, environment, source, timestamp):
    result = restic(command, environment, "backup", "--json", "--time", timestamp,
                    "--host", "warehouse-fixture", "--tag", TAG, str(source))
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    summaries = [message for message in messages if message.get("message_type") == "summary"]
    if len(summaries) != 1 or not summaries[0].get("snapshot_id"):
        raise AssertionError(f"Expected one backup summary, got {summaries!r}")
    return summaries[0]["snapshot_id"]


def expect(actual, expected, description):
    if actual != expected:
        raise AssertionError(f"{description}: expected {expected!r}, got {actual!r}")


def verify(executable, directory):
    repository = directory / "repository"
    source = directory / "exports"
    source.mkdir()
    report = source / REPORT_NAME
    environment = {key: value for key, value in os.environ.items() if not key.startswith("RESTIC_")}
    environment.update(RESTIC_PASSWORD=token_urlsafe(24), TZ="UTC")
    command = [str(executable), "--repo", str(repository), "--no-cache"]

    restic(command, environment, "init")
    report.write_bytes(ORIGINAL)
    first = backup(command, environment, source, "2026-01-08 10:00:00")
    report.write_bytes(CORRECTED)
    second = backup(command, environment, source, "2026-01-08 11:00:00")

    snapshots = json.loads(restic(command, environment, "snapshots", "--json", "--tag", TAG).stdout)
    expect(len(snapshots), 2, "snapshot count")
    expect({snapshot["id"][:8] for snapshot in snapshots},
           {first[:8], second[:8]}, "snapshot IDs from backup")
    print(f"Two report snapshots: old={first[:8]}, new={second[:8]}")

    historical = directory / "restored-original"
    restic(command, environment, "restore", f"{first}:{source}", "--target", str(historical))
    expect((historical / REPORT_NAME).read_bytes(), ORIGINAL, "original report bytes")
    print("Restore by earlier ID: shipment-101,1120")

    latest = directory / "restored-latest"
    restic(command, environment, "restore", f"latest:{source}", "--tag", TAG, "--target", str(latest))
    expect((latest / REPORT_NAME).read_bytes(), CORRECTED, "latest report bytes")
    expect(report.read_bytes(), CORRECTED, "active source report unchanged")
    print("Restore latest: shipment-101,1345; shipment-102,890")

    restic(command, environment, "check", "--read-data")
    print("Repository integrity check passed")

    rejected = restic(command, dict(environment, RESTIC_PASSWORD=token_urlsafe(24)),
                      "snapshots", check=False)
    if rejected.returncode == 0 or "wrong password" not in rejected.stderr.lower():
        raise AssertionError(f"Expected repository password rejection: {rejected.stderr.strip()}")
    print("Wrong password was rejected")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("restic", type=Path, help="path to the native restic executable")
    args = parser.parse_args()
    executable = args.restic.expanduser().resolve(strict=True)
    with TemporaryDirectory(prefix="mcl-restic-shipment-report-") as temporary:
        verify(executable, Path(temporary).resolve())


if __name__ == "__main__":
    main()
