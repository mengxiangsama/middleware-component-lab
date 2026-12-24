"""Run an isolated Gunicorn master twice. The fault fixture is local to this test."""
from http.client import HTTPConnection, RemoteDisconnected
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from prometheus_client.parser import text_string_to_metric_families

HERE = Path(__file__).resolve().parent


def app(environ, respond):
    from shipment_app import handle, metrics

    if environ["PATH_INFO"] == "/metrics":
        return metrics(environ, respond)

    def operation():
        marker = Path(os.environ["PROMETHEUS_MULTIPROC_DIR"]) / "interrupt-next"
        if marker.exists():
            marker.unlink()
            os._exit(17)  # Only this test worker. No finally blocks run.
        if environ["PATH_INFO"] == "/failure":
            raise ValueError("fixture")

    try:
        handle(operation)
        status = "200 OK"
    except ValueError:
        status = "409 Conflict"
    respond(status, [("Content-Type", "text/plain")])
    return [str(os.getpid()).encode()]


def request(port, path, expected=200):
    conn = HTTPConnection("127.0.0.1", port, timeout=6)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read().decode()
        if response.status != expected:
            raise AssertionError((path, response.status, body[:100]))
        return body
    finally:
        conn.close()


def expect(port, expected):
    samples = {s.name: s.value for family in text_string_to_metric_families(
        request(port, "/metrics")) for s in family.samples}
    actual = tuple(samples.get("shipment_" + name) for name in
                   ("started_total", "success_total", "failure_total", "jobs_inflight"))
    if actual != expected:
        raise AssertionError((actual, expected))
    return tuple(map(int, actual))


def exercise(root, hook):
    run = root / ("hook" if hook else "control")
    run.mkdir()
    env = dict(os.environ, PROMETHEUS_MULTIPROC_DIR=str(run))
    for key in ("prometheus_multiproc_dir", "GUNICORN_CMD_ARGS", "PORT", "WEB_CONCURRENCY"):
        env.pop(key, None)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        fd = listener.fileno()
        args = [sys.executable, "-B", "-m", "gunicorn", "-w", "1", "--bind", f"fd://{fd}",
                "--no-control-socket", "--log-level", "error", "--worker-tmp-dir", str(root)]
        if hook:
            args.extend(["-c", str(HERE / "worker_hooks.py")])
        master = subprocess.Popen(args + ["verify_restart:app"], cwd=HERE, env=env, pass_fds=(fd,))
    try:
        first = int(request(port, "/ok"))
        expect(port, (1, 1, 0, 0))
        (run / "interrupt-next").touch()
        try:
            request(port, "/ok")
        except (RemoteDisconnected, ConnectionResetError):
            pass
        else:
            raise AssertionError("interrupted request returned normally")
        stale = 0 if hook else 1
        before = expect(port, (2, 1, 0, stale))
        replacement = int(request(port, "/failure", 409))
        if first == replacement:
            raise AssertionError("no replacement")
        after = expect(port, (3, 1, 1, stale))
        print(f"master={master.pid} worker={first} replacement={replacement} port={port}")
        print(f"hook={hook} after exit={before} after explicit failure={after}")
    finally:
        if master.poll() is None:
            master.terminate()
        master.wait(timeout=8)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="shipment-workers-") as scratch:
        for enabled in (False, True):
            exercise(Path(scratch), enabled)
    print("PASS started=3 classified=2 unresolved=1")
