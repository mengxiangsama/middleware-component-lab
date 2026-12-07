import json
from pathlib import Path
import subprocess
import sys
import tempfile

import yaml

BINARY = sys.argv[1]
BASE_PATH = "/spec/template/spec/containers/0"
DEPLOYMENT = "shipment-dispatch"


def container(name, cpu):
    return {"name": name, "image": f"registry.example.invalid/{name}:1.3",
            "resources": {"limits": {"cpu": cpu, "memory": "128Mi"}}}


def render(directory, containers, patch):
    path = Path(directory)
    deployment = {"apiVersion": "apps/v1", "kind": "Deployment",
                  "metadata": {"name": DEPLOYMENT},
                  "spec": {"selector": {"matchLabels": {"app": DEPLOYMENT}},
                           "template": {"metadata": {"labels": {"app": DEPLOYMENT}},
                                        "spec": {"containers": containers}}}}
    settings = {"apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization",
                "resources": ["deployment.yaml"],
                "patches": [{"target": {"kind": "Deployment", "name": DEPLOYMENT},
                             "patch": json.dumps(patch)}]}
    for name, value in [("deployment.yaml", deployment), ("kustomization.yaml", settings)]:
        (path / name).write_text(json.dumps(value), encoding="utf-8")
    return subprocess.run([BINARY, "build", str(path)], capture_output=True, text=True, timeout=7)


def limits(result):
    assert result.returncode == 0, result.stderr
    resources = list(yaml.safe_load_all(result.stdout))
    assert len(resources) == 1 and resources[0]["metadata"]["name"] == DEPLOYMENT
    containers = resources[0]["spec"]["template"]["spec"]["containers"]
    assert len(containers) == 2
    assert {row["name"]: (row["image"], row["resources"]["limits"]["memory"]) for row in containers} == {
        name: (f"registry.example.invalid/{name}:1.3", "128Mi") for name in ("dispatch", "metrics")
    }
    return {row["name"]: row["resources"]["limits"]["cpu"] for row in containers}


replace_cpu = {"op": "replace", "path": BASE_PATH + "/resources/limits/cpu", "value": "500m"}
guarded = [{"op": "test", "path": BASE_PATH + "/name", "value": "dispatch"}, replace_cpu]
named = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": DEPLOYMENT},
         "spec": {"template": {"spec": {"containers": [
             {"name": "dispatch", "resources": {"limits": {"cpu": "500m"}}}
         ]}}}}
original = [container("dispatch", "200m"), container("metrics", "100m")]
reordered = list(reversed(original))

with tempfile.TemporaryDirectory(prefix="kustomize-shipment-target-") as tmp:
    assert limits(render(tmp, original, guarded)) == {"dispatch": "500m", "metrics": "100m"}
    assert limits(render(tmp, reordered, [replace_cpu])) == {"dispatch": "200m", "metrics": "500m"}
    rejected = render(tmp, reordered, guarded)
    assert rejected.returncode != 0 and not rejected.stdout.strip(), (rejected.stdout, rejected.stderr)
    assert "test" in rejected.stderr.lower() and "/containers/0/name" in rejected.stderr, rejected.stderr
    for arrangement in [original, reordered]:
        assert limits(render(tmp, arrangement, named)) == {"dispatch": "500m", "metrics": "100m"}
    print(subprocess.check_output([BINARY, "version"], text=True).strip())
    print("reordered naive=dispatch:200m metrics:500m; guard rejected with no rendered output")
    print("both orders named=dispatch:500m metrics:100m; image/memory unchanged")
