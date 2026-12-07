import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CONFIG = Path(__file__).with_name("vector.toml").read_text()
SAMPLES = [
    '{"order":"000021","units":7,"note":"lab-only-accepted"}',
    '{"order":"000042","units":0,"note":"lab-only-aborted"}',
    '{"order":"000057","units":2,"note":"lab-only-malformed"',
]
GOOD = {"kind": "shipment", "order": "000021", "units": 7}
REJECT = {"kind": "rejected", "reason": "shipment_record_rejected"}


def run(config):
    with tempfile.TemporaryDirectory(prefix="vector-shipment-reject-") as tmp:
        path = Path(tmp, "vector.toml")
        path.write_text(config, encoding="utf-8")
        env = {**os.environ, "LAB_VECTOR_DATA_DIR": tmp}
        result = subprocess.run([sys.argv[1], "--config", str(path)], text=True,
                                input="\n".join(SAMPLES) + "\n", timeout=27,
                                capture_output=True, env=env)
        assert result.returncode == 0, result.stderr
        return result.stdout, [json.loads(x) for x in result.stdout.splitlines() if x]


# Do NOT copy the negative control into a deployed pipeline. It only sees the
# synthetic records here and directs observations to captured stdout.
negative = CONFIG.replace('inputs = ["shape", "safe_reject"]',
                          'inputs = ["shape", "shape.dropped"]')
raw, rows = run(negative)
assert len(rows) == 3 and GOOD in rows
assert {r.get("message") for r in rows if r != GOOD} == set(SAMPLES[1:])
assert "lab-only-aborted" in raw and "lab-only-malformed" in raw

safe, rows = run(CONFIG)
assert len(rows) == 3
assert rows.count(GOOD) == 1 and rows.count(REJECT) == 2
assert "lab-only-" not in safe and all("message" not in row for row in rows)
print(subprocess.check_output([sys.argv[1], "--version"], text=True).strip())
print("direct dropped output retains both original lines; safe output has 1 accepted/7 units and 2 minimal rejects")
