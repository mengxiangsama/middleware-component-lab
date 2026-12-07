"""Publish a warehouse report only if Python emits strict JSON that Node can read."""
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def summary(warehouse, successful, requests):
    if type(successful) is not int or type(requests) is not int or not 0 <= successful <= requests:
        raise ValueError("invalid shipment counters")
    return {"warehouse": warehouse, "successful": successful, "requests": requests,
            "success_rate": successful / requests if requests else None}


def publish(path, payload):
    # Serialize first so errors cannot truncate a previously published report.
    encoded = json.dumps(payload, allow_nan=False, ensure_ascii=False)
    stage = path.with_suffix(".stage")
    try:
        stage.write_text(encoded, encoding="utf-8")
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)


with TemporaryDirectory(prefix="warehouse-json-") as tmp:
    root = Path(tmp)
    dst = root / "report.json"
    node_reader = """
const fs = require('node:fs');
const result = JSON.parse(fs.readFileSync(process.argv[1], 'utf8'));
process.stdout.write(JSON.stringify(result));
"""
    def read_in_node(path, check=True):
        return subprocess.run(["node", "-e", node_reader, str(path)],
                              capture_output=True, text=True, timeout=5, check=check)

    publish(dst, [summary("东仓", 0, 2)])
    old_bytes = dst.read_bytes()
    legacy = [{"warehouse": "西仓", "success_rate": math.nan}]
    (root / "legacy.json").write_text(json.dumps(legacy), encoding="utf-8")
    assert "NaN" in (root / "legacy.json").read_text()
    assert read_in_node(root / "legacy.json", check=False).returncode != 0
    for invalid in (math.nan, math.inf, -math.inf):
        try:
            publish(dst, [{"success_rate": invalid}])
        except ValueError:
            assert dst.read_bytes() == old_bytes
            assert not dst.with_suffix(".stage").exists()
        else:
            raise AssertionError("non-finite result published")
    publish(dst, [summary("东仓", 0, 2), summary("西仓", 0, 0), summary("南仓", 3, 4)])
    values = json.loads(read_in_node(dst).stdout)
    assert [(r["warehouse"], r["success_rate"]) for r in values] == [
        ("东仓", 0), ("西仓", None), ("南仓", 0.75)]
    print("legacy_json=REJECTED_BY_NODE nan_and_infinity=PRESERVED_PREVIOUS_REPORT")
    print("strict_json=ACCEPTED east=0 west=null south=0.75")
