import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


PIPELINE = Path(__file__).resolve().with_name("pipeline.yaml")
READY = '{"shipment_id":"S101","status":"READY"}'
SHIPPED = '{"shipment_id":"S102","status":"SHIPPED"}'
UNKNOWN_STATUS = '{"shipment_id":"S103","status":"PENDING"}'
MALFORMED = "not-json"
MISSING_ID = '{"status":"READY"}'
ARRAY_ID = '{"shipment_id":["S104"],"status":"READY"}'


def read_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def verify(connect, directory):
    accepted = directory / "accepted.jsonl"
    quarantine = directory / "quarantine.jsonl"
    inputs = [READY, UNKNOWN_STATUS, MALFORMED, MISSING_ID, ARRAY_ID, SHIPPED]
    result = subprocess.run(
        [connect, "run", str(PIPELINE)],
        input="\n".join(inputs) + "\n",
        text=True,
        cwd=directory,
        env={
            **os.environ,
            "ACCEPTED_OUTPUT": str(accepted),
            "QUARANTINE_OUTPUT": str(quarantine),
        },
        capture_output=True,
        timeout=20,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stdout + result.stderr)

    expected = [
        {"shipmentId": "S101", "status": "ready"},
        {"shipmentId": "S102", "status": "shipped"},
    ]
    actual = sorted(read_lines(accepted), key=lambda event: event["shipmentId"])
    if actual != expected:
        raise AssertionError(f"unexpected accepted events: {actual}")

    failures = read_lines(quarantine)
    reasons = {event["original"]: event["error"] for event in failures}
    expected_errors = {
        UNKNOWN_STATUS: "unknown shipment status",
        MALFORMED: "failed to parse value as JSON",
        MISSING_ID: "shipment_id must be a string",
        ARRAY_ID: "shipment_id must be a string",
    }
    if len(failures) != len(expected_errors) or reasons.keys() != expected_errors.keys():
        raise AssertionError(f"unexpected quarantine events: {failures}")
    for original, expected_error in expected_errors.items():
        if expected_error not in reasons[original]:
            raise AssertionError(f"unexpected failure reason: {reasons[original]}")

    print(f"accepted: {actual}", flush=True)
    for original in expected_errors:
        print(f"quarantine: {original} => {reasons[original]}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--redpanda-connect", default="redpanda-connect")
    args = parser.parse_args()
    connect = shutil.which(args.redpanda_connect)
    if connect is None:
        raise SystemExit("Install Redpanda Connect or supply its binary path.")
    connect = str(Path(connect).resolve())

    with TemporaryDirectory(prefix="redpanda-shipment-quarantine-") as temp:
        verify(connect, Path(temp))


if __name__ == "__main__":
    main()
