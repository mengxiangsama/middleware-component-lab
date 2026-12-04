import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
from threading import Thread
from http.client import HTTPConnection
from wsgiref.simple_server import make_server, WSGIRequestHandler

from prometheus_client import CollectorRegistry, Counter, Gauge, make_wsgi_app, multiprocess
from prometheus_client.parser import text_string_to_metric_families


def worker(total, active):
    Counter("shipment_events", "Processed warehouse events", registry=None).inc(total)
    Gauge("shipment_jobs_inflight", "Jobs in living workers",
          multiprocess_mode="livesum", registry=None).set(active)
    print("ready", flush=True)
    # Simulates jobs abandoned by a worker: no decrement to the Gauge.
    sys.stdin.read(1)


def start(root, total, inflight):
    env = dict(os.environ, PROMETHEUS_MULTIPROC_DIR=str(root))
    env.pop("prometheus_multiproc_dir", None)
    process = subprocess.Popen(
        [sys.executable, "-B", str(Path(__file__).resolve()), "worker",
         str(total), str(inflight)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
    )
    try:
        ready, _, _ = select.select([process.stdout], [], [], 5)
        if not ready or process.stdout.readline() != b"ready\n":
            raise AssertionError("worker did not record its samples")
        return process
    except BaseException:
        finish(process)
        raise


def finish(process):
    try:
        if not process.stdin.closed:
            process.stdin.close()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
    finally:
        process.stdout.close()


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *_):
        pass


def scrape(root):
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry, path=str(root))
    with make_server("127.0.0.1", 0, make_wsgi_app(registry), handler_class=QuietHandler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
        try:
            client.request("GET", "/metrics")
            response = client.getresponse()
            if response.status != 200:
                raise AssertionError(response.status)
            return {sample.name: sample.value
                    for family in text_string_to_metric_families(response.read().decode())
                    for sample in family.samples}
        finally:
            client.close()
            server.shutdown()
            thread.join(timeout=3)
            if thread.is_alive():
                raise AssertionError("scrape server did not shut down")


def expect(root, total, inflight):
    samples = scrape(root)
    actual = (samples.get("shipment_events_total"), samples.get("shipment_jobs_inflight"))
    if actual != (total, inflight):
        raise AssertionError(actual)
    return actual


def verify():
    with tempfile.TemporaryDirectory(prefix="prometheus-worker-mmap-") as scratch:
        current = Path(scratch) / "current"
        fresh = Path(scratch) / "fresh"
        current.mkdir()
        fresh.mkdir()
        a = start(current, 3, 2)
        try:
            b = start(current, 5, 4)
            try:
                print("two live workers:", expect(current, 8, 6))
                finish(a)
                if a.returncode != 0:
                    raise AssertionError(a.returncode)
                print("exited, not marked:", expect(current, 8, 6))
                multiprocess.mark_process_dead(a.pid, path=str(current))
                print("exit hook:", expect(current, 8, 4))
            finally:
                finish(b)
        finally:
            finish(a)
        print("new empty start:", expect(fresh, None, None))


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        worker(int(sys.argv[2]), int(sys.argv[3]))
    elif len(sys.argv) == 1:
        verify()
    else:
        raise SystemExit("run this script without arguments")
