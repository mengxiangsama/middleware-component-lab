from contextlib import contextmanager
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

SERVER, CLI, ROOT = map(Path, sys.argv[1:])


def interrupted(*_):
    raise SystemExit(143)


signal.signal(signal.SIGTERM, interrupted)


def args(port):
    return [str(CLI), "-h", "127.0.0.1", "-p", str(port), "-3", "-e"]


def raw(port, *command):
    return subprocess.check_output([*args(port), "--raw", *command], text=True,
                                   stderr=subprocess.PIPE, timeout=3)


def receipt(port, revision):
    # Interactive redis-cli reads these lines on the same connection.
    payload = f"SET lab:receipt:order-42 {revision}\nWAIT 1 2800\nWAITAOF 1 1 2800\n"
    out = subprocess.check_output([*args(port), "--json"], input=payload, text=True,
                                  stderr=subprocess.PIPE, timeout=10)
    return [json.loads(line) for line in out.splitlines()]


def until(proc, fn, seconds, msg):
    deadline = time.monotonic() + seconds
    while proc.poll() is None and time.monotonic() < deadline:
        try:
            if fn():
                return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        time.sleep(0.09)
    raise RuntimeError(msg)


@contextmanager
def instance(name, aof, upstream=None, *, reopen=False):
    directory = ROOT / name
    if reopen:
        if not (directory / "appendonlydir").is_dir():
            raise RuntimeError("missing AOF directory")
    else:
        directory.mkdir()
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        port = candidate.getsockname()[1]
    command = [str(SERVER), "--bind", "127.0.0.1", "--port", str(port),
               "--protected-mode", "yes", "--save", "", "--appendonly", aof,
               "--appendfsync", "always", "--dir", str(directory), "--daemonize", "no"]
    if upstream is not None:
        command += ["--replicaof", "127.0.0.1", str(upstream)]
    else:
        command += ["--repl-diskless-sync-delay", "0"]
    with (directory / "log").open("w+") as log:
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            until(proc, lambda: f"process_id:{proc.pid}" in raw(port, "INFO", "server").splitlines(),
                  8, "own Redis process not ready")
            if upstream is not None:
                until(proc, lambda: "master_link_status:up" in raw(port, "INFO", "replication").splitlines(),
                      12, "isolated replication not ready")
            print(f"server={name} pid={proc.pid} port={port}", flush=True)
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)


if __name__ == "__main__":
    with instance("primary", "yes") as primary:
        version = next(x for x in raw(primary, "INFO", "server").splitlines()
                       if x.startswith("redis_version:"))
        print(version)
        assert raw(primary, "GET", "lab:receipt:order-42").strip() == ""
        for mode, value, expected in [("no", "rev-1", ["OK", 1, [1, 0]]),
                                      ("yes", "rev-2", ["OK", 1, [1, 1]])]:
            with instance("replica-" + mode, mode, primary) as replica:
                # Check the replacement replica's baseline before attempting the business write.
                before = raw(replica, "GET", "lab:receipt:order-42").strip()
                assert before == ("" if mode == "no" else "rev-1"), before
                result = receipt(primary, value)
                assert result == expected, result
                assert raw(primary, "GET", "lab:receipt:order-42").strip() == value
                assert raw(replica, "GET", "lab:receipt:order-42").strip() == value
                print(f"replica AOF={mode}: old={before or '(nil)'} value={value} WAIT={result[1]} "
                      f"WAITAOF={result[2]} confirmation={'met' if result[2] == [1, 1] else 'not-met'}")
