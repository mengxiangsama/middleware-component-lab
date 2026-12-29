"""Validate the original JSON before resolving warehouse scan flags."""
import json
from pathlib import Path
import subprocess
import sys

FILTER = Path(__file__).with_name("resolve.jq")
ROSTER = {"east", "west"}
REQUIRED = {"east"}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def render(raw):
    config = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(config, dict) or set(config) != {"default_scan", "warehouses"}:
        raise ValueError("expected default_scan and warehouses")
    rows = config["warehouses"]
    if not isinstance(rows, list):
        raise ValueError("expected array")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"id", "scan_enabled"}:
            raise ValueError("unknown warehouse field or invalid row")
        key = row.get("id")
        if not isinstance(key, str) or key not in ROSTER or key in seen:
            raise ValueError("unexpected or duplicate warehouse")
        if key in REQUIRED and "scan_enabled" not in row:
            raise ValueError("explicit scan flag required")
        seen.add(key)
    if seen != ROSTER:
        raise ValueError("incomplete roster")
    # Resolve the validated object, without reopening a mutable input file.
    result = subprocess.run(
        ["jq", "-e", "-s", "-f", str(FILTER)], input=json.dumps(config, allow_nan=False),
        text=True, capture_output=True, timeout=5, check=True,
    )
    return result.stdout


if __name__ == "__main__":
    try:
        sys.stdout.write(render(sys.stdin.buffer.read().decode("utf-8")))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"scan configuration rejected: {exc}")
