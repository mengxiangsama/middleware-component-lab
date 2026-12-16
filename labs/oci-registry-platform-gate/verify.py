"""Boundary tests over a real loopback OCI Distribution registry."""
import gzip
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import urljoin, urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from platform_gate import OCI, GateError, NoRedirect, digest, verify


INDEX, MANIFEST, CONFIG, LAYER = (OCI + medium for medium in (
    "index.v1+json", "manifest.v1+json", "config.v1+json", "layer.v1.tar+gzip"))
RUN_ID = uuid4().hex
REPO = "lab/artifact-" + RUN_ID


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def desc(data, media, **extra):
    return dict(mediaType=media, digest=digest(data), size=len(data), **extra)


def exercise(base):
    browser = build_opener(ProxyHandler({}), NoRedirect())
    path = f"/v2/{REPO}"

    def http(method, suffix, body=None, content=None):
        headers = {"Content-Type": content} if content else {}
        return browser.open(Request(base + suffix, headers=headers, data=body, method=method), timeout=6)

    def blob(data):
        with http("POST", path + "/blobs/uploads/", b"") as res:
            assert res.status == 202
            loc = urljoin(base, res.headers["Location"])
        assert loc.startswith(base + path + "/blobs/uploads/")
        loc += ("&" if "?" in loc else "?") + urlencode({"digest": digest(data)})
        with http("PUT", loc[len(base):], data, "application/octet-stream") as res:
            assert res.status == 201 and res.headers["Docker-Content-Digest"] == digest(data)

    def publish(ref, data, mime):
        with http("PUT", path + "/manifests/" + ref, data, mime) as res:
            assert res.status == 201 and res.headers["Docker-Content-Digest"] == digest(data)

    files = io.BytesIO()
    with tarfile.open(fileobj=files, mode="w") as tar:
        text = b"fixture only; not an executable\n"
        info = tarfile.TarInfo("fixture.txt")
        info.size = len(text)
        tar.addfile(info, io.BytesIO(text))
    raw_layer = files.getvalue()
    layer = gzip.compress(raw_layer, mtime=0)
    blob(layer)

    images = {}
    for arch in ("amd64", "arm64"):
        config = encode(dict(os="linux", architecture=arch, config={},
                             rootfs=dict(type="layers", diff_ids=[digest(raw_layer)])))
        blob(config)
        manifest = encode(dict(schemaVersion=2, mediaType=MANIFEST,
                               config=desc(config, CONFIG), layers=[desc(layer, LAYER)]))
        publish(digest(manifest), manifest, MANIFEST)
        images[arch] = (manifest, config)

    def index(tag, *entries):
        data = encode(dict(schemaVersion=2, mediaType=INDEX, manifests=list(entries)))
        publish(tag, data, INDEX)
        return digest(data)

    def entry(image, platform):
        return desc(images[image][0], MANIFEST, platform=dict(os="linux", architecture=platform))

    def must_fail(ref, expected):
        try:
            verify(base, REPO, ref, "linux", "amd64")
        except GateError as e:
            assert expected in str(e), e
        else:
            raise AssertionError(f"{ref} unexpectedly passed")

    first = index("deploy", entry("arm64", "arm64"), entry("amd64", "amd64"))
    expected_child, expected_config = map(digest, images["amd64"])
    selected = verify(base, REPO, "deploy", "linux", "amd64")
    assert selected == dict(platform="linux/amd64", root_digest=first,
                            manifest_digest=expected_child, config_digest=expected_config)
    assert verify(base, REPO, "deploy", "linux", "arm64")["manifest_digest"] != expected_child
    cli = [sys.executable, "-B", str(Path(__file__).with_name("platform_gate.py")), base, REPO]
    ok = subprocess.run(cli + ["deploy", "linux/amd64"], capture_output=True, text=True, timeout=10)
    assert ok.returncode == 0 and json.loads(ok.stdout) == selected, ok
    print(f"destination index selects AMD64 child distinct from index: {expected_child}")
    index("deploy", entry("arm64", "arm64"))
    must_fail("deploy", "platform absent")
    bad = subprocess.run(cli + ["deploy", "linux/amd64"], capture_output=True, text=True, timeout=10)
    assert bad.returncode != 0 and "platform absent" in bad.stderr and not bad.stdout, bad
    assert verify(base, REPO, first, "linux", "amd64") == selected
    publish("single-arm", images["arm64"][0], MANIFEST)
    must_fail("single-arm", "config has different platform")
    assert verify(base, REPO, expected_child, "linux", "amd64")["root_digest"] == expected_child
    print("retag to ARM-only fails; pinned original index and exact AMD64 child still work")

    # This inner index really does lead to the AMD64 image. An outer descriptor
    # without a platform must not turn that into a definitive negative result.
    inner = encode(dict(schemaVersion=2, mediaType=INDEX, manifests=[entry("amd64", "amd64")]))
    publish(digest(inner), inner, INDEX)
    nested = desc(inner, INDEX)
    bare = desc(images["amd64"][0], MANIFEST)
    direct = entry("amd64", "amd64")
    cases = [
        ("nested-only", [nested], "nested index"),
        ("labelled-index", [dict(nested, platform=direct["platform"])], "nested index"),
        ("unlabelled", [bare], "incomplete platform"),
        ("incomplete", [dict(bare, platform={"os": "linux"})], "incomplete platform"),
        ("padded", [entry("amd64", "amd64 ")], "incomplete platform"),
        ("unknown-platform", [entry("amd64", "unknown")], "incomplete platform"),
        ("other-media", [dict(bare, mediaType="application/vnd.example.other")], "unclassified child type"),
        ("mixed-before", [nested, direct], "nested index"),
        ("mixed-after", [direct, nested], "nested index"),
        ("mixed-unlabelled", [direct, bare], "incomplete platform"),
        ("mixed-other", [direct, dict(bare, mediaType="application/vnd.example.other")], "unclassified child type"),
        ("mixed-arm", [entry("arm64", "arm64"), nested], "nested index"),
    ]
    for tag, entries, reason in cases:
        index(tag, *entries)
        must_fail(tag, "platform unresolved: " + reason)
    for tag in ("nested-only", "mixed-after", "unlabelled"):
        result = subprocess.run(cli + [tag, "linux/amd64"], capture_output=True, text=True, timeout=10)
        assert result.returncode == 1 and not result.stdout, result
        assert "platform unresolved" in result.stderr and "platform absent" not in result.stderr, result
    inner_result = verify(base, REPO, digest(inner), "linux", "amd64")
    assert inner_result == dict(selected, root_digest=digest(inner)), inner_result
    leaf_result = verify(base, REPO, bare["digest"], "linux", "amd64")
    assert leaf_result == dict(selected, root_digest=expected_child), leaf_result
    print(f"PASS unresolved indexes={len(cases)}; CLI refused 3 with no deployment output")
    print("PASS pinned inner index and unlabelled leaf resolve to the same AMD64 manifest and config")

    index("lying-label", entry("arm64", "amd64"))
    must_fail("lying-label", "config has different platform")
    index("ambiguous", entry("arm64", "amd64"), entry("amd64", "amd64"))
    must_fail("ambiguous", "multiple matches")
    must_fail("no-such-tag", "HTTP 404")
    print("wrong config despite AMD64 label, ambiguous entries and HTTP 404 fail for different reasons")

    exercise_tree(base, images, index, publish, cli, http)
    exercise_roles(base, images, index, publish, cli, blob)


def exercise_roles(base, images, index, publish, cli, blob):
    """A report can reuse the image config. Neither the platform nor that digest selects its role."""
    amd, config = images["amd64"]
    x86 = dict(os="linux", architecture="amd64")
    image = desc(amd, MANIFEST, platform=x86)
    report_type = "application/vnd.example.batch-report.v1+json"
    payload = encode({"batch": "fixture", "unmatched": 3})
    blob(payload)

    def report(arch):
        body = dict(json.loads(images[arch][0]), artifactType=report_type,
                    layers=[desc(payload, report_type)])
        encoded = encode(body)
        publish(digest(encoded), encoded, MANIFEST)
        return encoded

    def command(ref, tree):
        return subprocess.run(cli + (["--tree"] if tree else []) + [ref, "linux/amd64"],
                              capture_output=True, text=True, timeout=10)

    def refused(ref, tree):
        result = command(ref, tree)
        assert result.returncode == 1 and not result.stdout, result
        assert "platform unresolved" in result.stderr and "platform absent" not in result.stderr, result
        assert "artifactType" in result.stderr or "subject" in result.stderr, result

    attached = report("amd64")
    assert digest(attached) != digest(amd)
    assert json.loads(attached)["config"] == desc(config, CONFIG)
    # A subject alone is a relationship, not proof of what the attached content does.
    subject = desc(amd, MANIFEST)
    related = encode(dict(json.loads(amd), subject=subject))
    publish(digest(related), related, MANIFEST)
    publish("release-candidate", attached, MANIFEST)

    cases = ["release-candidate", digest(attached), digest(related)]
    for label, body, marker in [("report", attached, {"artifactType": report_type}),
                                ("related", related, {"subject": subject})]:
        # The descriptor omits the marker. The selected child itself must be read.
        cases.append(index(label + "-child", desc(body, MANIFEST, platform=x86)))
        root = encode(dict(schemaVersion=2, mediaType=INDEX, manifests=[image], **marker))
        publish(digest(root), root, INDEX)
        cases.append(digest(root))

    other = desc(report("arm64"), MANIFEST, platform=dict(os="linux", architecture="arm64"))
    marked = dict(other, artifactType=report_type)
    cases.extend([index("report-only", marked),
                  index("report-before", marked, image),
                  index("report-after", image, marked)])
    # A type on the descriptor alone calls for review, even if the body looks ordinary.
    declared = dict(image, artifactType=CONFIG)
    tagged = desc(attached, MANIFEST, platform=x86, artifactType=report_type)
    cases.extend([index("typed-config", declared),
                  index("same-platform-first", tagged, image),
                  index("same-platform-last", image, tagged)])
    assert len(set(cases)) == len(cases)
    for ref in cases:
        for tree in (False, True):
            refused(ref, tree)
    print(f"PASS role cases={len(cases)} x 2 modes: unresolved, exit 1, empty stdout")

    # Scope control: direct mode does not fetch a different platform's manifest.
    mixed = index("body-only-sibling", image, other)
    direct = command(mixed, False)
    assert direct.returncode == 0 and json.loads(direct.stdout)["manifest_digest"] == digest(amd)
    refused(mixed, True)
    print("PASS marker only inside ARM sibling: direct selects AMD64, tree pauses")

    # Retag the ordinary image. A retry pinned to the old report must stay blocked.
    publish("release-candidate", amd, MANIFEST)
    for tree in (False, True):
        current = verify(base, REPO, "release-candidate", "linux", "amd64", tree=tree)
        assert current == verify(base, REPO, digest(amd), "linux", "amd64", tree=tree)
        assert current["root_digest"] == current["manifest_digest"] == digest(amd)
        assert current["config_digest"] == digest(config)
        refused(digest(attached), tree)
    print("PASS retag selects image; pinned report still blocked despite identical AMD64 config")


def exercise_tree(base, images, index, publish, cli, http):
    def branch(*children, **fields):
        body = encode(dict(schemaVersion=2, mediaType=INDEX, manifests=list(children)))
        publish(digest(body), body, INDEX)
        return desc(body, INDEX, **fields)

    def audit(ref):
        return verify(base, REPO, ref, "linux", "amd64", tree=True)

    def refused(ref, reason):
        try:
            audit(ref)
        except GateError as error:
            assert reason in str(error), error
        else:
            raise AssertionError(f"unexpected tree match for {ref}")

    def command(ref):
        return subprocess.run(cli + ["--tree", ref, "linux/amd64"],
                              capture_output=True, text=True, timeout=10)

    amd = desc(images["amd64"][0], MANIFEST)
    arm = desc(images["arm64"][0], MANIFEST)
    x86 = dict(os="linux", architecture="amd64")
    arm_label = dict(os="linux", architecture="arm64")
    inner = branch(amd)
    middle = branch(inner, arm)
    root = index("release", middle)
    found = audit("release")
    assert found == dict(audit="metadata-only", platform="linux/amd64", root_digest=root,
                         path=[root, middle["digest"], inner["digest"], amd["digest"]],
                         nodes=5, leaves=2, manifest_digest=amd["digest"],
                         config_digest=digest(images["amd64"][1]))
    result = command(root)
    assert result.returncode == 0 and json.loads(result.stdout) == found, result
    assert audit(amd["digest"])["path"] == [amd["digest"]]
    index("release", branch(arm))
    refused("release", "platform absent after tree audit")
    result = command("release")
    assert result.returncode == 1 and not result.stdout and "platform absent after tree audit" in result.stderr
    assert audit(root) == found
    print("PASS tree nodes=5 leaves=2 path=4; retag absent, pinned root unchanged")

    # Different paths may lead to one digest. Changing the manifest annotations
    # produces a second digest with the same platform AND the same config.
    other = encode(dict(json.loads(images["amd64"][0]), annotations={"lab.revision": "2"}))
    publish(digest(other), other, MANIFEST)
    assert digest(other) != amd["digest"]
    for tag, candidate, count in [("alias", amd, 1), ("choices", desc(other, MANIFEST), 2)]:
        index(tag, candidate, inner)
        reason = f"paths=2 manifests={count}"
        refused(tag, reason)
        result = command(tag)
        assert result.returncode == 1 and not result.stdout and reason in result.stderr, result
    print("PASS matching paths=2 manifests=1 or 2; both refused without CLI output")

    # A known match cannot hide a mislabeled, unreadable or unsupported sibling.
    bad = [
        (dict(inner, platform=arm_label), "path conflicts"),
        (branch(dict(arm, platform=x86)), "path conflicts"),
        (dict(arm, platform={"os": "linux"}), "incomplete platform"),
        (dict(amd, size=amd["size"] + 1), "length/type mismatch"),
        (dict(arm, mediaType="application/vnd.example.other"), "unclassified child"),
        (dict(arm, artifactType="application/vnd.example.report"), "unclassified child"),
        (branch(dict(amd, platform=dict(x86, variant="v2")),
                platform=dict(x86, variant="v3")), "conflicting variants"),
    ]
    for child, reason in bad:
        for order in [[amd, child], [child, amd]]:
            index("inconsistent", *order)
            refused("inconsistent", reason)
    result = command("inconsistent")
    assert result.returncode == 1 and not result.stdout and "platform unresolved" in result.stderr
    print(f"PASS tree blocked {2 * len(bad)} inconsistent branches in both orders")

    chain = amd
    for _ in range(8):
        chain = branch(chain)
    assert audit(chain["digest"])["nodes"] == 9
    index("too-deep", chain)
    refused("too-deep", "traversal limit")
    index("at-limit", amd, *([arm] * 62))
    assert audit("at-limit")["nodes"] == 64
    index("too-wide", amd, *([arm] * 63))
    refused("too-wide", "traversal limit")
    print("PASS tree depth 8 and 64 visits allowed; depth 9 and 65 visits refused")

    # The root stays readable while another branch disappears during cleanup.
    # Delete only this fixture's child in the disposable loopback registry.
    transient = encode(dict(schemaVersion=2, mediaType=INDEX,
                            manifests=[dict(arm, platform=arm_label)]))
    key = digest(transient)
    publish(key, transient, INDEX)
    pinned = index("retention", amd, desc(transient, INDEX))
    before = audit(pinned)
    with http("DELETE", f"/v2/{REPO}/manifests/{key}") as response:
        assert response.status == 202
    result = command(pinned)
    assert result.returncode == 1 and not result.stdout, result
    assert "platform unresolved" in result.stderr and "HTTP 404" in result.stderr, result
    assert pinned in result.stderr and key in result.stderr and "platform absent" not in result.stderr
    publish(key, transient, INDEX)
    assert audit(pinned) == before
    print("PASS missing sibling HTTP 404 blocks direct match; same digest restored, audit identical")


def run(binary, root, extra=None):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = root / "config.yml"
    config.write_text(f"""version: 0.1
log:
  level: error
storage:
  delete:
    enabled: true
  filesystem:
    rootdirectory: {json.dumps(str(root / 'store'))}
http:
  addr: 127.0.0.1:{port}
  headers:
    X-Lab-Run: ["{RUN_ID}"]
""")
    base = f"http://127.0.0.1:{port}"
    # Do not let host registry settings change the listener or storage location.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("REGISTRY_", "OTEL_"))}
    env.update(OTEL_TRACES_EXPORTER="none", OTEL_SDK_DISABLED="true")
    with (root / "registry.log").open("w") as log:
        proc = subprocess.Popen([str(binary), "serve", str(config)], stdout=log, stderr=log, env=env)
        try:
            print(f"isolated registry pid={proc.pid} port={port}", flush=True)
            until = time.monotonic() + 8
            opener = build_opener(ProxyHandler({}), NoRedirect())
            while time.monotonic() < until and proc.poll() is None:
                try:
                    with opener.open(base + "/v2/", timeout=1) as response:
                        if (response.status != 200 or response.headers.get("X-Lab-Run") != RUN_ID
                                or proc.poll() is not None):
                            raise RuntimeError("unexpected registry instance")
                    break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError("registry didn't start")
            exercise(base)
            if extra is not None:
                extra(base)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
    try:
        verify(base, REPO, "deploy", "linux", "amd64")
    except GateError as e:
        assert "transport failed" in str(e), e
        print("stopped registry is transport failure, not an absent platform")
    else:
        raise AssertionError("stopped registry unexpectedly reachable")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O so all registry assertions are enabled")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="registry-platform-") as directory:
        run(binary, Path(directory))
