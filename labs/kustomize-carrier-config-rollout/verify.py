"""Compare actual Kustomize output for content-named and fixed-name ConfigMaps."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import yaml

HOME = Path(__file__).resolve().parent
binary = str(Path(sys.argv[1]).resolve())


def build(root, rev, fixed):
    root.mkdir()
    for name in ("deployment.yaml", "kustomization.yaml"):
        shutil.copyfile(HOME / name, root / name)
    kind = root / "kustomization.yaml"
    if fixed:
        kind.write_text(kind.read_text() + "generatorOptions:\n  disableNameSuffixHash: true\n")
    (root / "rules.env").write_text(f"ROUTE_REV={rev}\n")
    result = subprocess.check_output([binary, "build", str(root)], text=True, timeout=7)
    resources = {obj["kind"]: obj for obj in yaml.safe_load_all(result)}
    assert set(resources) == {"ConfigMap", "Deployment"}
    rules, dep = resources["ConfigMap"], resources["Deployment"]
    tmpl = dep["spec"]["template"]
    ref = tmpl["spec"]["containers"][0]["envFrom"][0]["configMapRef"]["name"]
    assert rules["data"]["ROUTE_REV"] == rev
    assert rules["metadata"]["name"] == ref
    return ref, tmpl


with TemporaryDirectory(prefix="kustomize-carrier-config-") as folder:
    p = Path(folder)
    old, old_template = build(p / "v1", "v1", False)
    new, new_template = build(p / "v2", "v2", False)
    assert old != new and old.startswith("carrier-rules-") and new.startswith("carrier-rules-")
    assert old_template != new_template
    assert old_template["metadata"] == new_template["metadata"]
    assert old_template["spec"]["containers"][0]["image"] == new_template["spec"]["containers"][0]["image"]

    a, ta = build(p / "fixed-v1", "v1", True)
    b, tb = build(p / "fixed-v2", "v2", True)
    assert a == b == "carrier-rules"
    assert ta == tb
    print(f"hashed={old}->{new} reference_tracks_config=YES pod_template_changed=YES")
    print("fixed=carrier-rules->carrier-rules data_updated=YES pod_template_changed=NO")
