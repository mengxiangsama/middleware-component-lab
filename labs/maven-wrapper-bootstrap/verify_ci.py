"""Exercise the CI preparation entry point with a real HTTP endpoint and Maven ZIP."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep

from verify import ARCHIVE, OFFICIAL, PROP, ROOT, TAG, capture, env_for

APACHE_ARCHIVE = f"https://archive.apache.org/dist/maven/maven-3/{TAG}/binaries/{ARCHIVE}"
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

        def bytes_response(self, body):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            requests.append(self.path)
            mode, name = self.path.strip("/").split("/")
            if name != ARCHIVE or mode in {"missing", "primary-missing"}:
                self.send_error(404)
                return
            if mode == "primary-denied":
                self.send_error(403)
                return
            if mode in {"primary-limited", "archive-limited", "custom-limited"}:
                self.send_error(429)
                return
            if mode == "archive-corrupt":
                self.bytes_response(b"not the pinned Maven release")
                return
            if mode == "always" or mode == "flaky" and requests.count(self.path) <= 2:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(zip_path.stat().st_size))
            self.end_headers()
            with zip_path.open("rb") as f:
                if mode in {"archive-slow", "archive-truncated"}:
                    self.wfile.write(f.read(zip_path.stat().st_size // 2))
                    self.wfile.flush()
                    if mode == "archive-truncated":
                        return
                    sleep(32)
                try:
                    shutil.copyfileobj(f, self.wfile)
                except (BrokenPipeError, ConnectionResetError):
                    if mode != "archive-slow":
                        raise

    props = root / "wrapper.properties"
    store = root / "runner-temp"
    store.mkdir()
    env = env_for(root / "fake-maven-user-home")
    with ThreadingHTTPServer(("127.0.0.1", 0), Artifact) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .05})
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"

            def bootstrap(mode, expected_pin=pin, *, url=None, run_env=None, supplied=None, deadline=18):
                props.write_text(f"distributionUrl={url or f'{base}/{mode}/{ARCHIVE}'}\n"
                                 f"distributionSha256Sum={expected_pin}\n")
                # stdout is reserved for the validated bin path exported to GITHUB_PATH.
                args = ["sh", str(INSTALL), str(props), str(store)]
                if supplied is not None:
                    args.append(str(supplied))
                return subprocess.run(args, cwd=root, env=run_env or env, timeout=deadline,
                                      text=True, capture_output=True)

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

            # Map exact official request URLs to the loopback fixture using only a
            # disposable PATH entry; actual curl performs all HTTP and status handling.
            # The production installer gets no test override for the fallback origin.
            real_curl = shutil.which("curl")
            assert real_curl is not None
            shim = root / "test-path" / "curl"
            shim.parent.mkdir()
            custom = f"https://packages.example.invalid/maven/{ARCHIVE}"

            def check_route(primary_mode, archive_mode, calls, requested=OFFICIAL, fail_reason=None,
                            expected_pin=pin, deadline=18):
                mapped = {
                    OFFICIAL: f"{base}/{primary_mode}/{ARCHIVE}",
                    APACHE_ARCHIVE: f"{base}/{archive_mode}/{ARCHIVE}",
                    custom: f"{base}/custom-limited/{ARCHIVE}",
                }
                shim.write_text(
                    "#!/usr/bin/env python3\nimport os, sys\n"
                    f"mapping = {mapped!r}\n"
                    "assert sys.argv[-2] == '--' and sys.argv[-1] in mapping, sys.argv\n"
                    "sys.argv[-1] = mapping[sys.argv[-1]]\n"
                    f"os.execv({real_curl!r}, [{real_curl!r}, *sys.argv[1:]])\n")
                shim.chmod(0o700)
                initial = len(requests)
                before = set(store.iterdir())
                test_env = dict(env, PATH=str(shim.parent) + ":" + env["PATH"])
                result = bootstrap("", expected_pin, url=requested, run_env=test_env, deadline=deadline)
                assert requests[initial:] == [f"/{mode}/{ARCHIVE}" for mode in calls], requests[initial:]
                if fail_reason is not None:
                    assert result.returncode != 0 and not result.stdout and fail_reason in result.stderr, result
                    assert set(store.iterdir()) == before, result
                else:
                    assert result.returncode == 0 and "Apache archive" in result.stderr, result
                    binary = Path(result.stdout.strip()) / "mvn"
                    assert binary.is_file() and store in binary.parents and not list(store.rglob("distribution.zip"))
                    ver = capture([str(binary), "--version"], cwd=root, env=env)
                    assert ver.returncode == 0 and f"Apache Maven {TAG}" in ver.stdout, ver.stdout

            limited = ["primary-limited"] * 3
            check_route("primary-limited", "archive-ok", [*limited, "archive-ok"])
            print("Central 429 x3 -> Apache archive 200 -> pinned Maven 3.9.11 starts")
            check_route("primary-limited", "archive-corrupt", [*limited, "archive-corrupt"],
                        fail_reason="SHA-256 mismatch")
            check_route("primary-limited", "archive-limited", [*limited, "archive-limited"],
                        fail_reason="Apache archive fetch failed (HTTP 429)")
            print("corrupt fallback rejected; fallback 429 stops after one request; no installed binaries left by failures")
            check_route("primary-limited", "archive-truncated", [*limited, "archive-truncated"],
                        fail_reason="Apache archive fetch failed (HTTP 200)")
            print("truncated fallback 200: no executable path or retained installer")
            check_route("primary-limited", "archive-slow", [*limited, "archive-slow"], deadline=75)
            print("fallback 200 with 32s mid-transfer pause: pinned Maven starts on one archive attempt")
            check_route("primary-denied", "archive-ok", ["primary-denied"],
                        fail_reason="distribution fetch failed (HTTP 403)")
            print("Central 403: one request, no fallback, no executable path")
            check_route("primary-missing", "archive-ok", ["primary-missing"],
                        fail_reason="distribution fetch failed (HTTP 404)")
            check_route("primary-ok", "archive-ok", ["primary-ok"], expected_pin="0" * 64,
                        fail_reason="SHA-256 mismatch")
            check_route("primary-limited", "archive-ok", ["custom-limited"] * 3, requested=custom,
                        fail_reason="distribution fetch failed (HTTP 429)")
            print("no fallback for Central 404, Central bad SHA-256, or custom mirror 429")

            # Local input is selected up front. Detect a curl invocation even
            # if it fails before reaching the HTTP server.
            marker = root / "unexpected-download"
            shim.write_text("#!/bin/sh\n: > unexpected-download\nexit 1\n")
            local_env = dict(env, PATH=str(shim.parent) + ":" + env["PATH"])
            before = list(requests)
            supplied = root / "approved releases" / ARCHIVE
            supplied.parent.mkdir()
            shutil.copyfile(zip_path, supplied)
            r = bootstrap("primary-denied", supplied=supplied, run_env=local_env)
            assert r.returncode == 0 and len(r.stdout.splitlines()) == 1, r.stderr
            approved = Path(r.stdout.strip()) / "mvn"
            assert store in approved.parents and approved.is_file()
            assert not list(store.rglob("distribution.zip"))
            with supplied.open("rb") as original:
                assert hashlib.file_digest(original, "sha256").hexdigest() == pin
            installed = set(store.iterdir())
            changed = bootstrap("primary-denied", "0" * 64, supplied=supplied, run_env=local_env)
            assert changed.returncode != 0 and not changed.stdout and "SHA-256 mismatch" in changed.stderr
            assert set(store.iterdir()) == installed
            supplied.write_bytes(b"incomplete replacement")
            for path, reason in (
                (supplied, "SHA-256 mismatch"),
                (root / "absent.zip", "readable file"),
                (supplied.parent, "readable file"),
                (ARCHIVE, "must be absolute"),
                ("", "must be absolute"),
            ):
                r = bootstrap("primary-denied", supplied=path, run_env=local_env)
                assert r.returncode != 0 and not r.stdout and reason in r.stderr, r
                assert set(store.iterdir()) == installed
            version = capture([str(approved), "--version"], cwd=root, env=env)
            assert version.returncode == 0 and f"Apache Maven {TAG}" in version.stdout
            shutil.copyfile(zip_path, supplied)
            recovered = bootstrap("primary-denied", supplied=supplied, run_env=local_env)
            assert recovered.returncode == 0
            fresh = Path(recovered.stdout.strip()) / "mvn"
            assert fresh.is_file() and store in fresh.parents and fresh != approved
            assert requests == before and not marker.exists()
            print("approved ZIP: Maven 3.9.11 ready; changed pin and 5 invalid inputs refused; "
                  "fresh install after repair; zero curl calls")
        finally:
            server.shutdown()
            thread.join(3)
    assert not thread.is_alive()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run verification without -O or PYTHONOPTIMIZE")
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: {sys.argv[0]} PATH_TO_OFFICIAL_ZIP ({OFFICIAL})")
    with TemporaryDirectory(prefix="maven-ci-test-") as tmp:
        exercise(Path(tmp).resolve(), Path(sys.argv[1]).resolve())
