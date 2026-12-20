#!/usr/bin/env python3
"""The real repository Maven Wrapper against a disposable local artifact endpoint."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
PROP = ROOT / ".mvn/wrapper/maven-wrapper.properties"
TAG = "3.9.11"
ARCHIVE = f"apache-maven-{TAG}-bin.zip"
OFFICIAL = f"https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/{TAG}/{ARCHIVE}"


def capture(args, *, cwd, env=None, timeout=25):
    return subprocess.run(args, cwd=cwd, env=env, timeout=timeout, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def env_for(home):
    env = os.environ.copy()
    for k in ("MVNW_REPOURL", "MVNW_USERNAME", "MVNW_PASSWORD", "MAVEN_HOME",
              "MAVEN_ARGS", "MAVEN_OPTS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS",
              "JDK_JAVA_OPTIONS", *[v for v in env if v.lower().endswith("_proxy")]):
        env.pop(k, None)
    home.mkdir(parents=True, exist_ok=True)
    env.update(HOME=str(home), MAVEN_SKIP_RC="1", MAVEN_USER_HOME=str(home),
               JDK_JAVA_OPTIONS=f'-Duser.home="{home}"', NO_PROXY="127.0.0.1", no_proxy="127.0.0.1",
               LC_ALL="C", MVNW_VERBOSE="true")
    return env


def wrapper(cwd, home, *args):
    return capture(["sh", str(cwd / "mvnw"), *args], cwd=cwd, env=env_for(home))


def check(proc, passed, text):
    assert (proc.returncode == 0) == passed and text in proc.stdout, proc.stdout


def main(work):
    cfg = dict(line.strip().split("=", 1) for line in PROP.read_text().splitlines()
               if line.strip() and not line.lstrip().startswith("#"))
    pin = cfg["distributionSha256Sum"]
    assert re.fullmatch("[0-9a-f]{64}", pin) and cfg["distributionUrl"] == OFFICIAL and cfg["wrapperVersion"] == "3.3.4"
    if len(sys.argv) == 2:
        archive = Path(sys.argv[1]).resolve()
    else:
        archive = work / ARCHIVE
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                        "--connect-timeout", "8", "--max-time", "45", "-o", str(archive), OFFICIAL],
                       check=True, timeout=48)
    with archive.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == pin, "Apache package does not match pinned SHA-256"

    requests = []

    class ReleaseEndpoint(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            requests.append(path)
            if path != f"/artifact/{ARCHIVE}":
                self.send_error(503 if path == f"/unavailable/{ARCHIVE}" else 404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(archive.stat().st_size))
            self.end_headers()
            with archive.open("rb") as f:
                shutil.copyfileobj(f, self.wfile)

    sandbox = work / "checkout"
    properties = sandbox / ".mvn/wrapper/maven-wrapper.properties"
    properties.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "mvnw", sandbox / "mvnw")
    (sandbox / "good.xml").write_text("""<project>
  <modelVersion>4.0.0</modelVersion>
  <groupId>fixture</groupId><artifactId>bootstrap</artifactId><version>1</version>
</project>""")
    (sandbox / "bad.xml").write_text("<project><modelVersion>")
    with ThreadingHTTPServer(("127.0.0.1", 0), ReleaseEndpoint) as server:
        t = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.04})
        t.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            def set_properties(sha, branch="artifact"):
                properties.write_text("wrapperVersion=3.3.4\ndistributionType=only-script\n"
                                      f"distributionUrl={base}/{branch}/{ARCHIVE}\ndistributionSha256Sum={sha}\n")

            set_properties(pin, "unavailable")
            home = work / "unavailable-cache"
            failed = wrapper(sandbox, home, "-v")
            assert failed.returncode != 0 and f"Apache Maven {TAG}" not in failed.stdout, failed.stdout
            assert requests == [f"/unavailable/{ARCHIVE}"] and not list(home.rglob("mvn"))
            print("cold HTTP 503: wrapper stopped before Maven launched; no installed distribution")

            set_properties("0" * 64)
            bad_home = work / "bad-cache"
            check(wrapper(sandbox, bad_home, "-v"), False, "SHA-256")
            assert requests[-1] == f"/artifact/{ARCHIVE}" and not list(bad_home.rglob("mvn"))
            print("cold wrong expected SHA-256: wrapper rejected the actual ZIP without installing it")

            set_properties(pin)
            good_home = work / "good-cache"
            check(wrapper(sandbox, good_home, "-v"), True, f"Apache Maven {TAG}")
            assert len(list(good_home.rglob("bin/mvn"))) == 1 and requests.count(f"/artifact/{ARCHIVE}") == 2
            before = list(requests)
            check(wrapper(sandbox, good_home, "-o", "-B", f"-Dmaven.repo.local={work / 'repository'}",
                          "-f", "good.xml", "validate"), True, "BUILD SUCCESS")
            check(wrapper(sandbox, good_home, "-o", "-B", f"-Dmaven.repo.local={work / 'repository'}",
                          "-f", "bad.xml", "validate"), False, "Non-readable POM")
            assert requests == before
            print("cold correct SHA-256: real Maven started; warm offline valid POM passes, invalid POM fails inside Maven")

            # Positive archive remains the official release. Only the test copy's
            # expected checksum changes; warm start is not a fresh integrity test.
            set_properties("0" * 64)
            check(wrapper(sandbox, good_home, "-v"), True, f"Apache Maven {TAG}")
            assert requests == before
            print("changed pin with the SAME warm wrapper cache: no re-download or fresh verification")
        finally:
            server.shutdown()
            t.join(3)
    assert not t.is_alive() and server.socket.fileno() == -1


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run verification without -O or PYTHONOPTIMIZE")
    if len(sys.argv) > 2 or sys.platform not in {"linux", "darwin"}:
        raise SystemExit("Linux/macOS: python3 -B verify.py [existing official Maven zip]")
    with TemporaryDirectory(prefix="maven-wrapper-bootstrap-") as tmp:
        main(Path(tmp).resolve())
