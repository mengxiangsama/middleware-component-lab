#!/usr/bin/env python3
"""Verify additive and breaking changes to the OrderCreated schema with Buf."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


LAB = Path(__file__).resolve().parent
SCENARIOS = ("baseline", "additive", "breaking", "renamed")
PROTO = "order/v1/order_created.proto"


def invoke(buf, cwd, *args, failure_rules=()):
    result = subprocess.run(
        [buf, *args], cwd=cwd, capture_output=True, text=True, timeout=30
    )
    expected_exit = 100 if failure_rules else 0
    if result.returncode != expected_exit:
        raise SystemExit(
            f"{cwd.name} {args[0]} expected exit {expected_exit}, got {result.returncode}\n"
            f"{result.stdout}{result.stderr}"
        )
    if failure_rules:
        diagnostics = [json.loads(line) for line in result.stdout.splitlines()]
        actual = {(diagnostic["path"], diagnostic["type"]) for diagnostic in diagnostics}
        expected = {(PROTO, rule) for rule in failure_rules}
        if actual != expected:
            raise SystemExit(f"{cwd.name} reported {actual}, expected {expected}\n{result.stdout}")
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buf", default="buf", help="Buf executable, defaults to buf on PATH")
    options = parser.parse_args()
    found = shutil.which(options.buf)
    if not found:
        parser.error("Buf executable not found. Install Buf or pass its path with --buf")
    buf = str(Path(found).resolve())
    print(f"Buf {invoke(buf, LAB, '--version')}", flush=True)

    with TemporaryDirectory(prefix="buf-order-compat-") as temporary:
        root = Path(temporary)
        for scenario in SCENARIOS:
            workspace = root / scenario
            shutil.copytree(LAB / "fixtures" / scenario, workspace)
            shutil.copyfile(LAB / "buf.yaml", workspace / "buf.yaml")
            invoke(buf, workspace, "lint")
            invoke(buf, workspace, "build")
        print("lint and build passed for all four workspaces", flush=True)

        checks = (
            ("additive", "FILE", "buf.yaml", ()),
            ("additive", "WIRE", "wire.yaml", ()),
            ("breaking", "FILE", "buf.yaml", ("FIELD_SAME_TYPE",)),
            ("breaking", "WIRE", "wire.yaml", ("FIELD_WIRE_COMPATIBLE_TYPE",)),
            ("renamed", "FILE", "buf.yaml", ("FIELD_SAME_JSON_NAME", "FIELD_SAME_NAME")),
            ("renamed", "WIRE", "wire.yaml", ()),
        )
        for scenario, category, config, rules in checks:
            invoke(
                buf, root / scenario, "breaking", "--against", str(root / "baseline"),
                "--config", str(LAB / config), "--error-format", "json", failure_rules=rules
            )
            outcome = "rejected (" + ", ".join(rules) + ")" if rules else "passed"
            print(f"{scenario} / {category} {outcome}", flush=True)


if __name__ == "__main__":
    main()
