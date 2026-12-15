"""Exercise the real scrape, recording rules and alert lifecycle with disposable binaries."""
from contextlib import contextmanager
import json
from multiprocessing import get_context
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode

from verify import JOB, SUCCESS, UNMATCHED, await_gateway, expect, group_path, push, request

LAB = Path(__file__).resolve().parent
A, B = "shanghai", "beijing"
MISSING = "ReconciliationReportMissingOrInvalid"
EXPIRED = "ReconciliationResultExpired"
FUTURE = "ReconciliationClockAhead"
DOWN = "ReconciliationGatewayUnavailable"
CURRENT = "shipment_reconcile:current_unmatched"
UP = 'up{job="batch_pushgateway"}'


def ports():
    with socket.socket() as first, socket.socket() as second:
        first.bind(("127.0.0.1", 0))
        second.bind(("127.0.0.1", 0))
        return first.getsockname()[1], second.getsockname()[1]


@contextmanager
def service(binary, port, work, *args):
    with (work / (binary.name + ".log")).open("ab") as log:
        proc = subprocess.Popen([str(binary), f"--web.listen-address=127.0.0.1:{port}", *args],
                                cwd=work, stdout=log, stderr=subprocess.STDOUT)
        try:
            await_gateway(proc, port)
            yield
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def publish(port, warehouse, count, completed):
    # The submitting process exits before the assertions on Prometheus.
    task = get_context("spawn").Process(target=push, args=(port, warehouse, count),
                                         kwargs={"completed_at": completed})
    task.start()
    try:
        task.join(8)
        expect(task.exitcode, 0, "short-lived publisher")
    finally:
        if task.is_alive():
            task.kill()
            task.join()
        task.close()


def api(prom, path):
    status, body = request(prom, "GET", "/api/v1/" + path)
    expect(status, 200, path)
    reply = json.loads(body)
    expect(reply["status"], "success", path)
    return reply["data"]


def values(prom, expr):
    result = api(prom, "query?" + urlencode({"query": expr}))["result"]
    samples = {row["metric"].get("warehouse"): float(row["value"][1]) for row in result}
    expect(len(samples), len(result), "one result per warehouse")
    return samples


def wait_for(read, expected, timeout=20):
    deadline = time.monotonic() + timeout
    while True:
        actual = read()
        if actual == expected:
            return
        if time.monotonic() >= deadline:
            expect(actual, expected, "Prometheus state")
        time.sleep(.15)


def check(prom, counts, firing, *, up=1):
    def snapshot():
        alerts = api(prom, "alerts")["alerts"]
        keys = {(a["labels"]["alertname"], a["labels"].get("warehouse"), a["state"])
                for a in alerts}
        return values(prom, UP), values(prom, CURRENT), keys

    wait_for(snapshot, ({None: up}, counts, {(name, wh, "firing") for name, wh in firing}))


def exercise(gateway, prometheus, work):
    port, prom = ports()
    shutil.copyfile(LAB / "freshness.yml", work / "freshness.yml")
    config = (LAB / "prometheus.yml").read_text()
    expect(config.count("127.0.0.1:9091"), 1, "local gateway target")
    (work / "prometheus.yml").write_text(config.replace("127.0.0.1:9091", f"127.0.0.1:{port}"))
    with service(prometheus, prom, work, "--config.file=prometheus.yml", "--storage.tsdb.path=data"):
        with service(gateway, port, work):
            publish(port, A, 0, int(time.time()))
            check(prom, {A: 0}, {(MISSING, B)})
            publish(port, B, 3, int(time.time()))
            check(prom, {A: 0, B: 3}, set())
            print("PASS fresh: Shanghai=0, Beijing missing -> 3, alert cleared")

            # Start near the cutoff and wait for real time to cross it without another PUT.
            completed = int(time.time()) - 3592
            publish(port, A, 0, completed)
            wait_for(lambda: values(prom, SUCCESS).get(A), completed)
            wait_for(lambda: 3592 <= values(prom, "shipment_reconcile:age_seconds").get(A, -1) <= 3600, True)
            check(prom, {A: 0, B: 3}, set())
            check(prom, {B: 3}, {(EXPIRED, A)})
            pushed = 'push_time_seconds{job="' + JOB + '"}'
            previous_push = values(prom, pushed)[A]
            publish(port, A, 0, completed)
            wait_for(lambda: values(prom, pushed)[A] > previous_push, True)
            check(prom, {B: 3}, {(EXPIRED, A)})
            expect(values(prom, UNMATCHED)[A], 0, "stale raw count still looks healthy")
            expect(values(prom, SUCCESS)[A], completed, "retry must not advance successful completion")
            expect(values(prom, f"timestamp({UNMATCHED}) - {SUCCESS}")[A] > 3600, True, "scrape age gap")
            print("PASS stale: up=1, raw Shanghai=0, fresh scrape and retry, expired alert still firing")

            publish(port, A, 0, int(time.time()) + 600)
            check(prom, {B: 3}, {(FUTURE, A)})
            publish(port, A, 0, None)  # Legacy count-only PUT removed the timestamp.
            check(prom, {B: 3}, {(MISSING, A)})
            publish(port, A, 0, int(time.time()))
            check(prom, {A: 0, B: 3}, set())
            print("PASS invalid: future clock -> incomplete PUT -> full result, Shanghai=0 restored")

            extra = group_path(B) + "/attempt/duplicate"
            body = (f"# TYPE {UNMATCHED} gauge\n{UNMATCHED} 0\n"
                    f"# TYPE {SUCCESS} gauge\n{SUCCESS} {int(time.time())}\n")
            expect(request(port, "PUT", extra, body)[0], 200, "unexpected second grouping key")
            check(prom, {A: 0}, {(MISSING, B)})
            expect(request(port, "DELETE", extra)[0], 202, "retire stray grouping key")
            check(prom, {A: 0, B: 3}, set())
            # Multiple labeled values in just one group must not yield two current counts.
            partials = (f'# TYPE {UNMATCHED} gauge\n{UNMATCHED}{{part="east"}} 1\n'
                        f'{UNMATCHED}{{part="west"}} 2\n# TYPE {SUCCESS} gauge\n'
                        f'{SUCCESS}{{part="east"}} {int(time.time())}\n'
                        f'{SUCCESS}{{part="west"}} {int(time.time())}\n')
            expect(request(port, "PUT", group_path(B), partials)[0], 200, "multiple samples in one group")
            check(prom, {A: 0}, {(MISSING, B)})
            publish(port, B, 3, int(time.time()))
            check(prom, {A: 0, B: 3}, set())
            print("PASS ambiguous: extra group and multi-sample PUT each hid Beijing, repair restored 3")

        check(prom, {}, {(DOWN, None)}, up=0)
        print("PASS gateway down: no current counts, one gateway alert, no warehouse alerts")
        with service(gateway, port, work):
            check(prom, {}, {(MISSING, A), (MISSING, B)})
            publish(port, B, 3, int(time.time()))
            check(prom, {B: 3}, {(MISSING, A)})
            publish(port, A, 0, int(time.time()))
            check(prom, {A: 0, B: 3}, set())
            print("PASS empty restart: both missing -> only Shanghai missing -> 0 and 3, no alerts")


def interrupt(*_):
    raise SystemExit("interrupted")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_freshness.py /path/to/pushgateway /path/to/prometheus")
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, interrupt)
    with TemporaryDirectory(prefix="mcl-batch-monitor-") as tmp:
        exercise(*(Path(p).resolve(strict=True) for p in sys.argv[1:]), Path(tmp))
