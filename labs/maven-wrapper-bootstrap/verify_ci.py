"""Exercise the CI preparation entry point with a real HTTP endpoint and Maven ZIP."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from verify import ARCHIVE, OFFICIAL, PROP, ROOT, TAG, capture, env_for

INSTALL = ROOT / "scripts/ci-maven-bootstrap.sh"


def exercise(root, zip_path):
    pin = next(line.split("=", 1)[1] for line in PROP.read_text().splitlines()
               if line.startswith("distributionSha256Sum="))
    with zip_path.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == pin
    requests = []

    class Artifact(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            requests.append(self.path)
            mode, name = self.path.strip("/").split("/")
            if name != ARCHIVE or mode == "missing":
                self.send_error(404)
                return
            if mode == "always" or mode == "flaky" and requests.count(self.path) <= 2:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(zip_path.stat().st_size))
            self.end_headers()
            with zip_path.open("rb") as f:
                shutil.copyfileobj(f, self.wfile)

    props = root / "wrapper.properties"
    store = root / "runner-temp"
    store.mkdir()
    env = env_for(root / "fake-maven-user-home")
    with ThreadingHTTPServer(("127.0.0.1", 0), Artifact) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .05})
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"

            def bootstrap(mode, expected_pin=pin):
                props.write_text(f"distributionUrl={base}/{mode}/{ARCHIVE}\n"
                                 f"distributionSha256Sum={expected_pin}\n")
                # stdout is reserved for the validated bin path exported to GITHUB_PATH.
                return subprocess.run(["sh", str(INSTALL), str(props), str(store)],
                                      cwd=root, env=env, timeout=18, text=True, capture_output=True)

            for mode, expected_pin, calls, why in (
                ("always", pin, 3, "distribution fetch failed"),
                ("missing", pin, 1, "distribution fetch failed"),
                ("wrong", "0" * 64, 1, "SHA-256 mismatch"),
                ("no-pin", "", 0, "expected one pinned SHA-256"),
            ):
                before = len(requests)
                r = bootstrap(mode, expected_pin)
                assert r.returncode != 0 and not r.stdout and why in r.stderr, r
                assert len(requests) - before == calls and not list(store.iterdir()), requests
                print(f"{mode}: {calls} HTTP requests; no executable path; no retained work")

            r = bootstrap("flaky")
            assert r.returncode == 0 and requests.count(f"/flaky/{ARCHIVE}") == 3, r
            mvn = Path(r.stdout.strip()) / "mvn"
            assert mvn.is_file() and store in mvn.parents and not list(store.rglob("distribution.zip")), r
            version = capture([str(mvn), "--version"], cwd=ROOT, env=env)
            assert version.returncode == 0 and f"Apache Maven {TAG}" in version.stdout, version.stdout
            print(f"503, 503, 200: verified ZIP, executable Maven {TAG} path; no archive retained")
            (root / "broken.xml").write_text("<project><modelVersion>")
            broken = capture([str(mvn), "--batch-mode", "-o", f"-Dmaven.repo.local={root / 'repository'}", "-f", "broken.xml", "verify"],
                             cwd=root, env=env)
            assert broken.returncode != 0 and "Non-readable POM" in broken.stdout, broken.stdout
            assert requests.count(f"/flaky/{ARCHIVE}") == 3
            print("separate Maven Verify: invalid POM stays failed, no distribution retry")
        finally:
            server.shutdown()
            thread.join(3)
    assert not thread.is_alive()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: {sys.argv[0]} PATH_TO_OFFICIAL_ZIP ({OFFICIAL})")
    with TemporaryDirectory(prefix="maven-ci-test-") as tmp:
        exercise(Path(tmp).resolve(), Path(sys.argv[1]).resolve())
