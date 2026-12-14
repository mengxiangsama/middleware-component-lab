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


def run(binary, root, extra=None):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = root / "config.yml"
    config.write_text(f"""version: 0.1
log:
  level: error
storage:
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
