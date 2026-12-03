import argparse
import json
import subprocess
from pathlib import Path


LAB = Path(__file__).resolve().parent


def verify(conftest: str, service: str, expected_namespace: str | None = None):
    result = subprocess.run(
        [
            conftest, "test", "--combine", "--policy", "policy", "--output", "json",
            "fixtures/deployment.yaml", f"fixtures/{service}",
            "fixtures/service-without-selector.yaml",
        ],
        cwd=LAB,
        capture_output=True,
        text=True,
        timeout=20,
    )
    expected_failures = []
    if expected_namespace is not None:
        expected_failures.append(
            f"Service {expected_namespace}/warehouse-stock has no matching Deployment pod template"
        )
    expected_code = 1 if expected_failures else 0
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise SystemExit(f"{service}: exit {result.returncode}, invalid report: {result.stderr}") from error

    failures = [failure["msg"] for item in report for failure in item.get("failures", [])]
    if result.returncode != expected_code or failures != expected_failures:
        raise SystemExit(f"{service}: exit {result.returncode}, report {report}, stderr {result.stderr}")
    print(f"{service}: exit {result.returncode}, {failures[0] if failures else 'no violations'}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--conftest", default="conftest")
    args = parser.parse_args()
    verify(args.conftest, "service.yaml")
    verify(args.conftest, "service-wrong-label.yaml", "warehouse-preview")
    verify(args.conftest, "service-wrong-namespace.yaml", "warehouse-prod")


if __name__ == "__main__":
    main()
