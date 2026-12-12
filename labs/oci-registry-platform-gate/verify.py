"""Boundary tests over a real loopback OCI Distribution registry."""
import gzip
import io
import json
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

from platform_gate import OCI, GateError, digest, verify


INDEX, MANIFEST, CONFIG, LAYER = (OCI + medium for medium in (
    "index.v1+json", "manifest.v1+json", "config.v1+json", "layer.v1.tar+gzip"))
REPO = "lab/artifact"


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def desc(data, media, **extra):
    return dict(mediaType=media, digest=digest(data), size=len(data), **extra)


def exercise(base):
    browser = build_opener(ProxyHandler({}))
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

    index("lying-label", entry("arm64", "amd64"))
    must_fail("lying-label", "config has different platform")
    index("ambiguous", entry("arm64", "amd64"), entry("amd64", "amd64"))
    must_fail("ambiguous", "multiple matches")
    must_fail("no-such-tag", "HTTP 404")
    print("wrong config despite AMD64 label, ambiguous entries and HTTP 404 fail for different reasons")


def run(binary, root):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = root / "config.yml"
    config.write_text(f"""version: 0.1
log:
  level: error
storage:
  filesystem:
    rootdirectory: {root / 'store'}
http:
  addr: 127.0.0.1:{port}
""")
    base = f"http://127.0.0.1:{port}"
    with (root / "registry.log").open("w+") as log:
        proc = subprocess.Popen([str(binary), "serve", str(config)], stdout=log, stderr=log)
        try:
            until = time.monotonic() + 8
            opener = build_opener(ProxyHandler({}))
            while time.monotonic() < until and proc.poll() is None:
                try:
                    with opener.open(base + "/v2/", timeout=1) as response:
                        assert response.status == 200
                    break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError("registry didn't start")
            exercise(base)
        except BaseException:
            log.seek(0)
            print(log.read()[-2500:], file=sys.stderr)
            raise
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
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    binary = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="registry-platform-") as directory:
        run(binary, Path(directory))
