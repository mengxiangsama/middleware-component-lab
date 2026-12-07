from pathlib import Path
import shutil
import subprocess
import sys

import yaml


root = Path(__file__).resolve().parent
helm = sys.argv[1] if len(sys.argv) > 1 else shutil.which("helm")
if not helm:
    raise SystemExit("helm was not found")


def run(*args):
    return subprocess.run([helm, *args], text=True, capture_output=True, timeout=10)


def must(*args):
    p = run(*args)
    if p.returncode:
        raise AssertionError(p.stderr)
    return p.stdout


chart = str(root / "chart")
closed = ["-f", str(root / "values-closed.yaml")]
must("lint", "--strict", chart, *closed)
a = yaml.safe_load(must("template", "scan", chart))["data"]
b = yaml.safe_load(must("template", "scan", chart, *closed))["data"]
c = yaml.safe_load(must("template", "scan", chart, "--set", "scanner.enabled=false"))["data"]
assert a == {"BAD_SCAN_ENABLED": "true", "SCAN_ENABLED": "true"}
assert b == c == {"BAD_SCAN_ENABLED": "true", "SCAN_ENABLED": "false"}
bad = run("template", "scan", chart, "--set-string", "scanner.enabled=false")
assert bad.returncode != 0 and "boolean" in bad.stderr, bad.stderr
print("defaults=true/true file_false=true/false set_false=true/false set_string=REJECTED")
