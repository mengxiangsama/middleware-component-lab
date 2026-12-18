"""Deliver two real OrdersScrapeUnconfirmed episodes to a loopback ticket receiver."""
import contextlib
import json
import queue
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from tickets import record
from verify import HOST, LAB_DIR, QuietHandler, run_service

sys.path.insert(0, str(LAB_DIR.parent / "prometheus-rules"))
from verify_coverage import A, B, ALERT, endpoint, prometheus, publish

SOURCE = "orders-local"
opener = build_opener(ProxyHandler({}))


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def states(path):
    with contextlib.closing(sqlite3.connect(path)) as db:
        return dict(db.execute("SELECT started, state FROM incidents"))


@contextlib.contextmanager
def receiver(path, deliveries):
    gate = threading.Lock()
    first = True

    class Handler(QuietHandler):
        def do_POST(self):
            nonlocal first
            if self.path != "/webhook":
                return self.send_error(404)
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with gate:
                result = record(path, SOURCE, body)
                # Reopen after commit and deliberately fail the first HTTP response.
                snapshot = states(path)
                code = 500 if first else 204
                first = False
                self.send_response(code)
                self.end_headers()
                deliveries.put((body, code, result, snapshot))

    with ThreadingHTTPServer((HOST, 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


@contextlib.contextmanager
def manager(directory, port):
    config = directory / "manager.yml"
    template = (LAB_DIR / "alertmanager.yml").read_text()
    require(template.count("127.0.0.1:18083/") == 1, "Unexpected webhook URL")
    config.write_text(template.replace("127.0.0.1:18083/", f"{HOST}:{port}/"))
    subprocess.run(["amtool", "check-config", str(config)], check=True)
    log = directory / "manager.log"
    with run_service(["alertmanager", f"--config.file={config}", "--cluster.listen-address=",
                      f"--web.listen-address={HOST}:0", f"--storage.path={directory / 'am'}"],
                     log) as process:
        for _ in range(150):
            require(process.poll() is None, "Alertmanager exited")
            match = re.search(r'address="?127\.0\.0\.1:([1-9]\d*)', log.read_text())
            if match:
                yield f"""
alerting:
  alertmanagers:
    - static_configs:
        - targets: ["{HOST}:{match[1]}"]
"""
                return
            time.sleep(0.1)
        raise TimeoutError("No Alertmanager listener")


def wait_up(url, expected):
    query = urlencode({"query": 'up{job="orders"}'})
    for _ in range(80):
        time.sleep(0.25)
        try:
            with opener.open(url + "query?" + query, timeout=2) as response:
                rows = json.load(response)["data"]["result"]
        except OSError:
            continue
        actual = {row["metric"]["instance"]: int(row["value"][1]) for row in rows}
        if len(rows) == len(expected) and actual == expected:
            return
    raise TimeoutError(f"Missing scrape state {expected}")


def expect(deliveries, status, code, delta, timeout=30):
    body, observed, result, snapshot = deliveries.get(timeout=timeout)
    alert, = body["alerts"]
    labels = alert["labels"]
    require((observed, result) == (code, delta), (observed, result))
    require((labels["alertname"], labels["instance"], alert["status"]) == (ALERT, A, status),
            "Wrong alert, target or status")
    print(f"PASS {status} HTTP={code} opened={result[0]} closed={result[1]} "
          f"states={sorted(snapshot.values())}", flush=True)
    return body, alert["startsAt"], snapshot


def exercise(directory, url, a, b, deliveries, db):
    both = {A: a, B: b}
    healthy = {A: 1, B: 1}
    wait_up(url, healthy)
    publish(directory, {B: b})
    wait_up(url, {B: 1})
    first, start, snap = expect(deliveries, "firing", 500, (1, 0), 165)
    require(snap == {start: "open"}, "First write was not committed")
    retry, again, after = expect(deliveries, "firing", 204, (0, 0))
    require(again == start and after == snap and retry["groupKey"] == first["groupKey"],
            "Retry changed incident")
    a.failing.set()
    publish(directory, both)
    wait_up(url, {A: 0, B: 1})
    a.failing.clear()
    wait_up(url, healthy)
    resolved, end, snap = expect(deliveries, "resolved", 204, (0, 1))
    require(end == start and snap == {start: "closed"}, "First incident not closed")

    publish(directory, {B: b})
    wait_up(url, {B: 1})
    second, new, snap = expect(deliveries, "firing", 204, (1, 0), 165)
    require(new != start and second["groupKey"] == first["groupKey"]
            and second["alerts"][0]["labels"] == first["alerts"][0]["labels"]
            and snap == {start: "closed", new: "open"}, "Recurrence lost")
    for stale in (first, resolved):
        require(record(db, SOURCE, stale) == (0, 0) and states(db) == snap, "Stale replay")
    print("PASS same group and labels, new startsAt, old firing/resolved replay unchanged")
    publish(directory, both)
    wait_up(url, healthy)
    _, end, snap = expect(deliveries, "resolved", 204, (0, 1))
    require(end == new and snap == {start: "closed", new: "closed"}, "Bad final state")
    try:
        deliveries.get(timeout=5)
    except queue.Empty:
        print("PASS two closed, no extra delivery within 5s")
    else:
        raise AssertionError("Extra notification")


def verify_retry(directory):
    # Alertmanager 0.35.0 logs successful retries at the default log level.
    attempts = [line for line in (directory / "manager.log").read_text().splitlines()
                if "receiver=orders-webhook" in line and ALERT in line]
    require(any("will retry later" in line and "attempts=1" in line
                and "serverError" in line for line in attempts), "No server error retry")
    require(any("Notify success" in line and "attempts=2 " in line for line in attempts),
            "No confirmation of the second attempt")
    print("PASS Alertmanager serverError attempts=1 then success attempts=2")


def main():
    deliveries = queue.Queue()
    with tempfile.TemporaryDirectory(prefix="orders-tickets-") as tmp, contextlib.ExitStack() as stack:
        directory = Path(tmp)
        db = directory / "tickets.db"
        a, b = stack.enter_context(endpoint()), stack.enter_context(endpoint())
        publish(directory, {A: a, B: b})
        port = stack.enter_context(receiver(db, deliveries))
        config = stack.enter_context(manager(directory, port))
        url = stack.enter_context(prometheus(directory, extra_config=config))
        exercise(directory, url, a, b, deliveries, db)
        verify_retry(directory)


if __name__ == "__main__":
    main()
