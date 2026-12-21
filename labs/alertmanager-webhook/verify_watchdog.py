#!/usr/bin/env python3
"""One real Prometheus/Alertmanager chain and a separately clocked local receiver."""
from contextlib import contextmanager, ExitStack
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

from verify import HOST, LAB_DIR, QuietHandler, run_service


@contextmanager
def endpoint(handler):
    with ThreadingHTTPServer((HOST, 0), handler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"{HOST}:{httpd.server_port}"
        finally:
            httpd.shutdown()
            thread.join(timeout=2)


def free_address():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return f"{HOST}:{sock.getsockname()[1]}"


def until(predicate, why, seconds=35):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.08)
    raise AssertionError(why)


class Receiver:
    def __init__(self):
        self.lock = threading.Lock()
        self.firing = []
        self.order_events = []
        self.last = None

    def receive(self, message, now):
        assert message["receiver"] == "watchdog-lab" and not message.get("truncatedAlerts")
        with self.lock:
            for row in message["alerts"]:
                labels = row["labels"]
                name, status = labels["alertname"], row["status"]
                if name == "OrdersPipelineHeartbeat" and labels.get("monitor") == "orders-lab":
                    if status == "firing":
                        self.last = now
                        self.firing.append(now)
                elif name == "OrdersMetricsUnreachable":
                    self.order_events.append(status)

    def snapshot(self):
        with self.lock:
            return (tuple(self.firing), tuple(self.order_events),
                    self.last is not None and time.monotonic() - self.last <= 7)


def verify(work):
    receiver = Receiver()
    bad = threading.Event()
    bad.set()

    class Orders(QuietHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
            elif bad.is_set():
                self.send_error(503)
            else:
                body = b"orders_lab_ready 1\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    class Webhook(QuietHandler):
        def do_POST(self):
            if self.path != "/watch":
                self.send_error(404)
                return
            receiver.receive(json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                             time.monotonic())
            self.send_response(204)
            self.end_headers()

    with ExitStack() as stack:
        orders = stack.enter_context(endpoint(Orders))
        hook = stack.enter_context(endpoint(Webhook))
        opener = build_opener(ProxyHandler({}))

        def scrape_status():
            try:
                with opener.open(f"http://{orders}/metrics", timeout=2) as reply:
                    return reply.status
            except HTTPError as error:
                return error.code

        prom, am = free_address(), free_address()
        while prom == am:
            am = free_address()
        pc = work / "prometheus.yml"
        ac = work / "alertmanager.yml"
        pc.write_text(f"""global:
  scrape_interval: 1s
  evaluation_interval: 1s
  external_labels:
    monitor: orders-lab
rule_files:
  - "{LAB_DIR / 'watchdog-rules.yml'}"
alerting:
  alertmanagers:
    - static_configs:
        - targets: ['{am}']
scrape_configs:
  - job_name: orders
    static_configs:
      - targets: ['{orders}']
""")
        ac.write_text(f"""route:
  receiver: watchdog-lab
  group_by: [alertname, monitor]
  group_wait: 1s
  group_interval: 1s
  repeat_interval: 2s
receivers:
  - name: watchdog-lab
    webhook_configs:
      - url: 'http://{hook}/watch'
        send_resolved: true
""")
        subprocess.run(["promtool", "check", "config", str(pc)], check=True, timeout=12)
        subprocess.run(["amtool", "check-config", str(ac)], check=True, timeout=12)
        sink = stack.enter_context(run_service(
            ["alertmanager", f"--config.file={ac}", f"--web.listen-address={am}",
             "--cluster.listen-address=", f"--storage.path={work/'am'}"], work / "am.log"))

        def start(tag):
            return stack.enter_context(run_service(
                ["prometheus", f"--config.file={pc}", f"--web.listen-address={prom}",
                 "--rules.alert.resend-delay=2s", f"--storage.tsdb.path={work/tag}"],
                work / f"{tag}.log"))

        first = start("first")
        until(lambda: len(receiver.snapshot()[0]) >= 2 and "firing" in receiver.snapshot()[1],
              "missing heartbeat repeat or orders firing")
        assert first.poll() is None and sink.poll() is None and receiver.snapshot()[2]
        print("initial: at least two heartbeat deliveries; order scrape failing; monitoring receiver fresh", flush=True)
        first.kill()
        assert first.wait(timeout=5) == -9
        until(lambda: "resolved" in receiver.snapshot()[1] and not receiver.snapshot()[2],
              "expected expired order alert and lost heartbeat after killing Prometheus")
        assert sink.poll() is None and scrape_status() == 503
        last_count = len(receiver.snapshot()[0])
        old_orders = len(receiver.snapshot()[1])
        print("Prometheus killed: order alert resolved, scrape endpoint still 503, heartbeat overdue", flush=True)

        second = start("second")
        until(lambda: len(receiver.snapshot()[0]) > last_count and receiver.snapshot()[2] and
              "firing" in receiver.snapshot()[1][old_orders:],
              "monitoring did not resume while orders still failing")
        assert second.poll() is None and sink.poll() is None and bad.is_set()
        print("monitoring restarted: heartbeat fresh again, order failure reported again", flush=True)
        prior_recovery = len(receiver.snapshot()[1])
        bad.clear()
        assert scrape_status() == 200
        until(lambda: "resolved" in receiver.snapshot()[1][prior_recovery:] and receiver.snapshot()[2],
              "missing recovery while monitoring remains fresh")
        assert second.poll() is None and sink.poll() is None
        print("actual endpoint recovery: resolved with heartbeat still fresh", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without optimization; assertions required")
    for binary in ("prometheus", "promtool", "alertmanager", "amtool"):
        if shutil.which(binary) is None:
            raise SystemExit(f"missing {binary} in PATH")
    with tempfile.TemporaryDirectory(prefix="orders-watchdog-") as root:
        directory = Path(root)
        try:
            verify(directory)
        except Exception:
            for log in sorted(directory.glob("*.log")):
                print(log.name, log.read_text(errors="replace")[-2400:])
            raise
