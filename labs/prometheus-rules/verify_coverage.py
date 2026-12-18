"""Exercise file discovery and the full two-minute alert on loopback."""
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

LAB = Path(__file__).resolve().parent
HOST = "127.0.0.1"
A, B = "orders-a", "orders-b"
ALERT = "OrdersScrapeUnconfirmed"


class Metrics(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.server.failing.is_set():
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(self.server.metrics())

    def log_message(self, *args):
        pass


@contextmanager
def endpoint(metrics=lambda: b"orders_example 1\n"):
    with HTTPServer((HOST, 0), Metrics) as server:
        server.failing = threading.Event()
        server.metrics = metrics
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def publish(directory, endpoints):
    groups = [{"targets": [f"{HOST}:{server.server_port}"], "labels": {"instance": name}}
              for name, server in endpoints.items()]
    draft = directory / "targets.tmp"
    draft.write_text(json.dumps(groups), encoding="utf-8")
    draft.replace(directory / "targets.json")


@contextmanager
def prometheus(directory, rules="coverage.yml", extra_config=""):
    shutil.copyfile(LAB / rules, directory / rules)
    (directory / "prometheus.yml").write_text(f"""\
global:
  scrape_interval: 1s
  scrape_timeout: 800ms
  evaluation_interval: 1s
rule_files: [{rules}]
scrape_configs:
  - job_name: orders
    file_sd_configs:
      - files: [targets.json]
        refresh_interval: 1s
{extra_config}""", encoding="utf-8")
    with serve(directory) as url:
        yield url


@contextmanager
def serve(directory):
    """Run a checked configuration with a private TSDB and loopback listener."""
    subprocess.run(["promtool", "check", "config", "prometheus.yml"], cwd=directory, check=True)
    log = directory / "server.log"
    with log.open("w") as output:
        process = subprocess.Popen(
            ["prometheus", "--config.file=prometheus.yml", "--storage.tsdb.path=data",
             f"--web.listen-address={HOST}:0"], cwd=directory, stdout=output, stderr=output)
        try:
            # Prometheus 3.16.0 reports the port assigned by the OS at startup.
            for _ in range(150):
                if process.poll() is not None:
                    raise RuntimeError(f"Prometheus exited with code {process.returncode}")
                match = re.search(r'address="?127\.0\.0\.1:([1-9]\d*)', log.read_text(encoding="utf-8"))
                if match:
                    yield f"http://{HOST}:{match[1]}/api/v1/"
                    return
                time.sleep(0.1)
            raise TimeoutError("No Prometheus loopback listener")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def exercise(directory, url, a, b):
    opener = build_opener(ProxyHandler({}))

    def get(path):
        with opener.open(url + path, timeout=3) as response:
            return json.load(response)["data"]

    def wait(expected, state, since=None, timeout=30, observations=1):
        deadline = time.monotonic() + timeout
        matches = 0
        last = None
        while time.monotonic() < deadline:
            time.sleep(0.5)
            try:
                samples = get("query?" + urlencode({"query": 'up{job="orders"}'}))["result"]
                alerts = get("alerts")["alerts"]
            except HTTPError as error:
                if error.code == 503 and not state and since is None:
                    continue  # Startup readiness.
                raise
            up = {s["metric"]["instance"]: int(s["value"][1]) for s in samples}
            active = [(x["labels"]["alertname"], x["labels"]["instance"], x["state"])
                      for x in alerts]
            last = up, active
            if since and (up.get(B) != 1 or len(alerts) != 1 or alerts[0]["activeAt"] != since):
                raise AssertionError(f"B failed or A incident changed: {last}")
            wanted = [(ALERT, A, state)] if state else []
            if len(samples) == len(expected) and up == expected and active == wanted:
                matches += 1
                if matches == observations:
                    return alerts[0]["activeAt"] if alerts else None
            else:
                matches = 0
        raise TimeoutError(f"Expected {expected}, {state}, last observed {last}")

    wait({A: 1, B: 1}, None)
    print("PASS both up=1 alerts=0")
    publish(directory, {B: b})
    since = wait({B: 1}, "pending")
    print("PASS A absent B=1 up_zero_series=0 pending=A")
    wait({B: 1}, "firing", since, timeout=145)
    # Compare evaluation timestamps, not wall time since the discovery file changed.
    query = 'ALERTS{alertname="OrdersScrapeUnconfirmed",alertstate="firing",instance="orders-a"}[3m]'
    series, = get("query?" + urlencode({"query": query}))["result"]
    first_firing = series["values"][0][0]
    elapsed = first_firing - datetime.fromisoformat(since).timestamp()
    if not 119.999 <= elapsed < 121.001:
        raise AssertionError(f"Unexpected firing delay: {elapsed}s")
    print(f"PASS A absent B=1 firing=A elapsed={elapsed:.3f}s")
    a.failing.set()
    publish(directory, {A: a, B: b})
    wait({A: 0, B: 1}, "firing", since, observations=6)
    print("PASS A rejoined HTTP=503 up=0 B=1 firing=A same_activeAt")
    a.failing.clear()
    wait({A: 1, B: 1}, None, observations=4)
    print("PASS A recovered B=1 alerts=0")


def main():
    with tempfile.TemporaryDirectory(prefix="orders-coverage-") as tmp, endpoint() as a, endpoint() as b:
        directory = Path(tmp)
        publish(directory, {A: a, B: b})
        with prometheus(directory) as url:
            exercise(directory, url, a, b)


if __name__ == "__main__":
    main()
