import json
from pathlib import Path
import shutil
import subprocess

FILTER = Path(__file__).with_name("resolve.jq")
JQ = shutil.which("jq")
if not JQ:
    raise SystemExit("jq is required")


def run(raw):
    return subprocess.run(
        [JQ, "-e", "-s", "-f", str(FILTER)], input=raw, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, check=False,
    )


def accepted(config, expected):
    result = run(json.dumps(config))
    assert result.returncode == 0 and json.loads(result.stdout) == expected, result
    return json.loads(result.stdout)


def rejected(raw):
    result = run(raw)
    assert result.returncode != 0 and result.stdout == "", result


def main():
    print(subprocess.check_output([JQ, "--version"], text=True).strip())
    switches = {"default_scan": True, "warehouses": [
        {"id": "east", "scan_enabled": False}, {"id": "west"}, {"id": "north", "scan_enabled": True}
    ]}
    naive = subprocess.check_output(
        [JQ, "-c", ".default_scan as $default | [.warehouses[] | (.scan_enabled // $default)]"],
        input=json.dumps(switches), text=True, timeout=5,
    )
    assert json.loads(naive) == [True, True, True]
    print("naive // with default true re-enables explicitly disabled east")
    correct = accepted(switches, [
        {"id": "east", "scan_enabled": False, "source": "override"},
        {"id": "west", "scan_enabled": True, "source": "default"},
        {"id": "north", "scan_enabled": True, "source": "override"},
    ])
    print(f"presence check: {correct}")
    switches["default_scan"] = False
    accepted(switches, [
        {"id": "east", "scan_enabled": False, "source": "override"},
        {"id": "west", "scan_enabled": False, "source": "default"},
        {"id": "north", "scan_enabled": True, "source": "override"},
    ])

    for override in (None, "false", 0, {}):
        rejected(json.dumps({"default_scan": True, "warehouses": [
            {"id": "west"}, {"id": "east", "scan_enabled": override}
        ]}))
    for bad in ({"warehouses": [{"id": "east"}]},
                {"default_scan": "true", "warehouses": [{"id": "east"}]},
                {"default_scan": True, "warehouses": []},
                {"default_scan": True, "warehouses": [{"id": "east"}, {"id": "east"}]}):
        rejected(json.dumps(bad))
    for raw in ("", '{"bad"', json.dumps(switches) + "\n" + json.dumps(switches)):
        rejected(raw)
    print("PASS: absent inherits; explicit false preserved; invalid inputs never output a partial set")


if __name__ == "__main__":
    main()
