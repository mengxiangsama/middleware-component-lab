#!/usr/bin/env python3
"""One real Prometheus/Alertmanager chain and a separately clocked local receiver."""
from contextlib import contextmanager, ExitStack
from http.server import ThreadingHTTPServer
import json
import multiprocessing
from pathlib import Path
import shutil
import socket
import sys
import subprocess
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

from verify import HOST, LAB_DIR, QuietHandler, run_service
from watchdog_tickets import Tickets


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
    def __init__(self, grace):
        self.lock = threading.Lock()
        self.firing = []
        self.order_events = []
        self.last = None
        self.grace = grace
        self.tickets = None
        self.resolved = []
        self.firing_orders = []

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
                    if self.tickets is not None:
                        self.tickets.receipt(row, now)
                        if status == "firing":
                            self.firing_orders.append(row)
                        if status == "resolved":
                            age = None if self.last is None else now - self.last
                            self.resolved.append((row, age))

    def snapshot(self):
        with self.lock:
            return (tuple(self.firing), tuple(self.order_events),
                    self.last is not None and time.monotonic() - self.last <= self.grace)


def ticket_worker(pipe, path, target):
    with pipe:
        tickets = Tickets(path, target)
        pipe.send(True)
        while True:
            try:
                method, args = pipe.recv()
            except EOFError:
                return
            if method not in {"receipt", "begin_probe", "accept_probe", "rows"}:
                raise ValueError(method)
            pipe.send(getattr(tickets, method)(*args))


class TicketProcess:
    """Only the ticket worker is replaced; the loopback webhook stays up."""
    def __init__(self, stack, path, target):
        ctx = multiprocessing.get_context("spawn")
        self.rpc_lock = threading.Lock()
        self.pipe, child = ctx.Pipe()
        self.process = ctx.Process(target=ticket_worker, args=(child, path, target))
        self.process.start()
        child.close()
        stack.callback(self.stop)
        assert self.reply() is True

    def reply(self):
        if not self.pipe.poll(3):
            raise TimeoutError("ticket worker did not reply")
        return self.pipe.recv()

    def __getattr__(self, method):
        if method not in {"receipt", "begin_probe", "accept_probe", "rows"}:
            raise AttributeError(method)

        def call(*args):
            with self.rpc_lock:
                self.pipe.send((method, args))
                return self.reply()

        return call

    def stop(self):
        if self.pipe.closed:
            return
        self.pipe.close()
        if self.process.is_alive():
            self.process.kill()
        self.process.join(3)
        assert not self.process.is_alive()
        self.process.close()

    def hard_stop(self):
        self.process.kill()
        self.process.join(3)
        assert self.process.exitcode == -9
        self.stop()


def verify(work, closure=False, restart=False, hard_stop=False, identity=False):
    receiver = Receiver(grace=12 if closure else 7)
    bad = threading.Event()
    bad.set()
    uid = ["pod-A"]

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
                if identity and uid[0] is not None:
                    self.send_header("X-Lab-Instance-UID", uid[0])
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
        def open_tickets():
            path = work / "tickets.sqlite"
            return TicketProcess(stack, path, orders) if hard_stop else Tickets(path, orders, approved_uid="pod-A" if identity else None)

        if closure:
            receiver.tickets = open_tickets()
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
        if closure:
            until(lambda: receiver.resolved, "old resolved did not reach webhook")
            with receiver.lock:
                old, age = receiver.resolved[0]
            assert age is not None and 0 <= age < receiver.grace, age
            assert scrape_status() == 503 and receiver.tickets.rows() == [(1,0)]
            assert not receiver.tickets.accept_probe(receiver.tickets.begin_probe(1), orders, 503)
            print(f"resolved arrived {age:.2f}s after heartbeat, inside {receiver.grace}s grace; ticket 1 stays open", flush=True)
        until(lambda: "resolved" in receiver.snapshot()[1] and not receiver.snapshot()[2],
              "expected expired order alert and lost heartbeat after killing Prometheus")
        assert sink.poll() is None and scrape_status() == 503
        if closure:
            assert receiver.tickets.rows() == [(1,0)]
        last_count = len(receiver.snapshot()[0])
        old_orders = len(receiver.snapshot()[1])
        print("Prometheus killed: order alert resolved, scrape endpoint still 503, heartbeat overdue", flush=True)

        second = start("second")
        until(lambda: len(receiver.snapshot()[0]) > last_count and receiver.snapshot()[2] and
              "firing" in receiver.snapshot()[1][old_orders:],
              "monitoring did not resume while orders still failing")
        assert second.poll() is None and sink.poll() is None and bad.is_set()
        print("monitoring restarted: heartbeat fresh again, order failure reported again", flush=True)
        if closure:
            assert scrape_status() == 503 and receiver.tickets.rows() == [(1,0)]
            assert not receiver.tickets.accept_probe(receiver.tickets.begin_probe(1), "wrong-target", 200)
            print("restarted heartbeat and wrong-target success did not close ticket 1", flush=True)
        if identity:
            def observe():
                url = f"http://{orders}/metrics"
                with opener.open(url, timeout=2) as reply:
                    assert reply.geturl() == url
                    ids = reply.headers.get_all("X-Lab-Instance-UID") or []
                    return reply.status, ids[0] if len(ids) == 1 else None

            # The exact same address becomes healthy, but belongs to a different instance.
            before = len(receiver.snapshot()[1])
            uid[0] = "pod-B"
            bad.clear()
            until(lambda: "resolved" in receiver.snapshot()[1][before:] and receiver.snapshot()[2],
                  "same-address replacement never resolved the real scrape alert")
            assert second.poll() is None and sink.poll() is None
            probe = receiver.tickets.begin_probe(1)
            status, seen = observe()
            assert (status, seen) == (200, "pod-B")
            assert not receiver.tickets.accept_probe(probe, orders, status, seen)
            assert receiver.tickets.rows() == [(1,0)]
            print("same address: pod-B returns 200 and real resolved arrives; pod-A ticket stays open", flush=True)
            with receiver.lock:
                receiver.tickets = Tickets(work / "tickets.sqlite", orders, approved_uid="pod-B")
            assert receiver.tickets.begin_probe(1).instance_uid == "pod-A"
            for response_uid in (None, "pod-B", "pod-A"):
                uid[0] = response_uid
                status, seen = observe()
                assert (status, seen) == (200, response_uid)
                closed = receiver.tickets.accept_probe(receiver.tickets.begin_probe(1), orders, status, seen)
                assert closed == (response_uid == "pod-A")
            assert receiver.tickets.rows() == [(1,1)]
            assert receiver.tickets.begin_probe(1) is None
            bad.set()
            until(lambda: receiver.tickets.rows() == [(1,1),(2,0)], "expected new incident")
            assert receiver.tickets.begin_probe(2).instance_uid == "pod-B"
            print("reopened SQLite with B approved: missing/B proof rejected for ticket 1; A closed once; new ticket pins B",
                  flush=True)
            return

        prior_recovery = len(receiver.snapshot()[1])
        bad.clear()
        assert scrape_status() == 200
        until(lambda: "resolved" in receiver.snapshot()[1][prior_recovery:] and receiver.snapshot()[2],
              "missing recovery while monitoring remains fresh")
        assert second.poll() is None and sink.poll() is None
        print("actual endpoint recovery: resolved with heartbeat still fresh", flush=True)
        if closure:
            assert receiver.tickets.rows() == [(1,0)]  # even new resolved is not evidence
            probe = receiver.tickets.begin_probe(1)
            status = scrape_status()
            assert status == 200
            if restart:
                # A successful response obtained before restart has not been committed.
                # A re-failure and handler restart occur while that result is still fresh.
                bad.set()
                assert scrape_status() == 503
                with receiver.lock:
                    if hard_stop:
                        receiver.tickets.hard_stop()
                        print("old ticket worker exited with SIGKILL before proof commit", flush=True)
                    receiver.tickets = open_tickets()
                    assert receiver.tickets.rows() == [(1,0)]
                    original_firing = receiver.firing_orders[0]
                    receiver.tickets.receipt(old, time.monotonic())
                assert time.monotonic() - probe.started < 4
                assert not receiver.tickets.accept_probe(probe, orders, status)
                assert receiver.tickets.rows() == [(1,0)]
                print("reopened SQLite: still-fresh pre-restart 200 and old resolved leave ticket 1 open",
                      flush=True)
                bad.clear()
                probe = receiver.tickets.begin_probe(1)
                status = scrape_status()
                assert status == 200
            assert receiver.tickets.accept_probe(probe, orders, status)
            assert not receiver.tickets.accept_probe(probe, orders, status)
            if hard_stop:
                with receiver.lock:
                    receiver.tickets.hard_stop()
                    receiver.tickets = open_tickets()
                    assert receiver.tickets.rows() == [(1,1)]
                    assert not receiver.tickets.accept_probe(probe, orders, status)
                print("second SIGKILL after proof commit: ticket 1 remains closed", flush=True)
            if restart:
                receiver.tickets.receipt(original_firing, time.monotonic())
                assert receiver.tickets.rows() == [(1,1)], "persisted firing receipt should suppress reopen"
                print("fresh post-restart 200 closed once; replayed firing did not open another ticket",
                      flush=True)
            # Make sure Prometheus has observed recovery before arranging another real firing.
            bad.set()
            until(lambda: receiver.tickets.rows() == [(1,1),(2,0)], "refailure did not open ticket 2")
            receiver.tickets.receipt(old, time.monotonic())
            assert not receiver.tickets.accept_probe(probe, orders, status)
            assert receiver.tickets.rows() == [(1,1),(2,0)]
            print("fresh matching probe closed ticket 1 once; old resolved and old probe left ticket 2 open",
                  flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without optimization; assertions required")
    if sys.argv[1:] not in ([], ["--closure"], ["--receiver-restart"], ["--worker-hard-stop"], ["--instance-identity"]):
        raise SystemExit("usage: verify_watchdog.py [--closure | --receiver-restart | --worker-hard-stop | --instance-identity]")
    for binary in ("prometheus", "promtool", "alertmanager", "amtool"):
        if shutil.which(binary) is None:
            raise SystemExit(f"missing {binary} in PATH")
    with tempfile.TemporaryDirectory(prefix="orders-watchdog-") as root:
        directory = Path(root)
        try:
            hard_stop = sys.argv[1:] == ["--worker-hard-stop"]
            verify(directory, closure=bool(sys.argv[1:]),
                   restart=hard_stop or sys.argv[1:] == ["--receiver-restart"], hard_stop=hard_stop,
                   identity=sys.argv[1:] == ["--instance-identity"])
        except Exception:
            for log in sorted(directory.glob("*.log")):
                print(log.name, log.read_text(errors="replace")[-2400:])
            raise
