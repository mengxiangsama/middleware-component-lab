"""Contrast the bare jq filter with the guarded publishing command."""
import json
from pathlib import Path
import subprocess
import sys

from verify import run

GUARD = Path(__file__).with_name("guard.py")
GOOD = '{"default_scan":true,"warehouses":[{"id":"east","scan_enabled":false},{"id":"west"}]}'


def invoke(raw):
    return subprocess.run([sys.executable, "-B", str(GUARD)], input=raw,
                          text=True, capture_output=True, timeout=10)


def main():
    typo = GOOD.replace("scan_enabled", "scan_enabeld")
    duplicate = GOOD.replace("false", 'false,"scan_enabled":true')
    for raw in (typo, duplicate):
        assert json.loads(run(raw).stdout)[0]["scan_enabled"] is True
    print("bare jq: typo and duplicate both enable east")
    bad = [
        typo, duplicate, GOOD.replace("true", 'false,"default_scan":true'),
        GOOD.replace(',"scan_enabled":false', ''), GOOD.replace(',{"id":"west"}', ''),
        GOOD.replace("west", "east"), GOOD.replace("west", "north"),
        GOOD.replace("false", "null"), GOOD.replace("false", '"false"'), GOOD + GOOD,
    ]
    for raw in bad:
        result = invoke(raw)
        assert result.returncode != 0 and not result.stdout, result
    print("rejected without output:", len(bad))
    first = invoke(GOOD)
    second = invoke(GOOD)
    assert first.returncode == second.returncode == 0 and first.stdout == second.stdout
    assert json.loads(first.stdout) == [
        {"id": "east", "scan_enabled": False, "source": "override"},
        {"id": "west", "scan_enabled": True, "source": "default"},
    ]
    print("corrected twice: east=false (override), west=true (default)")


if __name__ == "__main__":
    main()
