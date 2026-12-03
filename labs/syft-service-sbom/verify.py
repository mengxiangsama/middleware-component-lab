import json
import os
from pathlib import Path
import subprocess
import sys

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXPECTED_EDGES = {
    ("ansi-regex", "strip-ansi"),
    ("picocolors", "shipment-tracking-service"),
    ("strip-ansi", "shipment-tracking-service"),
}


def scan(syft, release, include_dev):
    return json.loads(subprocess.run(
        [
            syft,
            "scan",
            f"dir:{FIXTURES / release}",
            "--override-default-catalogers",
            "javascript-lock-cataloger",
            "--quiet",
            "-o",
            "syft-json",
        ],
        env={
            **os.environ,
            "SYFT_CHECK_FOR_APP_UPDATE": "false",
            "SYFT_JAVASCRIPT_SEARCH_REMOTE_LICENSES": "false",
            "SYFT_JAVASCRIPT_INCLUDE_DEV_DEPENDENCIES": str(include_dev).lower(),
        },
        stdout=subprocess.PIPE,
        check=True,
        text=True,
        timeout=20,
    ).stdout)


def require_equal(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def verify_inventory(document, label, picocolors_version, include_dev):
    artifacts = document["artifacts"]
    expected = {
        f"pkg:npm/picocolors@{picocolors_version}",
        "pkg:npm/shipment-tracking-service@1.0.0",
        "pkg:npm/strip-ansi@7.1.2",
        "pkg:npm/ansi-regex@6.6.0",
    }
    if include_dev:
        expected.add("pkg:npm/typescript@5.9.3")

    purls = [artifact["purl"] for artifact in artifacts]
    require_equal(f"{label} packages", sorted(purls), sorted(expected))
    require_equal(f"{label} cataloger", {artifact["foundBy"] for artifact in artifacts},
                  {"javascript-lock-cataloger"})

    names = {artifact["id"]: artifact["name"] for artifact in artifacts}
    edges = {
        (names[relationship["parent"]], names[relationship["child"]])
        for relationship in document["artifactRelationships"]
        if relationship["type"] == "dependency-of"
    }
    require_equal(f"{label} dependency-of relationships", edges, EXPECTED_EDGES)
    print(f"{label}: {', '.join(sorted(purls))}")
    return set(purls)


def verify(syft):
    runtime_inventories = {}
    for release, picocolors_version in (("before", "1.1.0"), ("after", "1.1.1")):
        runtime_inventories[release] = verify_inventory(
            scan(syft, release, False), f"{release}/runtime", picocolors_version, False
        )
        verify_inventory(scan(syft, release, True), f"{release}/with-dev", picocolors_version, True)

    removed = runtime_inventories["before"] - runtime_inventories["after"]
    added = runtime_inventories["after"] - runtime_inventories["before"]
    require_equal("removed production components", removed, {"pkg:npm/picocolors@1.1.0"})
    require_equal("added production components", added, {"pkg:npm/picocolors@1.1.1"})
    print("Production change: pkg:npm/picocolors@1.1.0 -> pkg:npm/picocolors@1.1.1")


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "syft")
