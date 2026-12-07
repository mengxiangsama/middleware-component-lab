import argparse
from contextlib import closing
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time


def stop(_signal, _frame):
    raise SystemExit("interrupted")


signal.signal(signal.SIGTERM, stop)
parser = argparse.ArgumentParser()
parser.add_argument("--binary", required=True)
binary = parser.parse_args().binary
DAYS30, DAYS45 = 30 * 86400, 45 * 86400


def line(stream):
    raw = stream.readline()
    assert raw.endswith(b"\r\n"), raw
    return raw[:-2].decode("ascii")


def call(stream, command):
    stream.write(command.encode("ascii") + b"\r\n")
    return line(stream)


def stats(stream):
    stream.write(b"stats\r\n")
    values = {}
    while (item := line(stream)) != "END":
        prefix, key, value = item.split(" ", 2)
        assert prefix == "STAT"
        values[key] = value
    return values


with tempfile.TemporaryDirectory(prefix="memcached-ttl-socket-") as run:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    log_path = Path(run) / "server.log"
    with log_path.open("w+") as log:
        proc = subprocess.Popen([binary, "-l", "127.0.0.1", "-p", str(port), "-U", "0",
                                 "-m", "16", "-t", "1"], stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 5
            conn = None
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    conn = socket.create_connection(("127.0.0.1", port), timeout=0.5)
                    break
                except OSError:
                    time.sleep(0.05)
            if conn is None:
                log.seek(0)
                raise RuntimeError(log.read())
            with closing(conn), conn.makefile("rwb", buffering=0) as wire:
                conn.settimeout(3)
                info = stats(wire)
                assert int(info["pid"]) == proc.pid, "unexpected server on test port"
                assert info["version"] == "1.6.46", info["version"]
                now = int(info["time"])

                def store(key, exptime):
                    assert call(wire, f"set {key} 0 {exptime} 4\r\nrule") == "STORED"

                def ttl(key):
                    reply = call(wire, f"mg {key} t")
                    if reply == "EN":
                        return None
                    assert reply.startswith("HD t"), reply
                    return int(reply[4:])

                store("coupon:30-days", DAYS30)
                store("coupon:30-days-plus-one", DAYS30 + 1)
                store("coupon:wrong-45", DAYS45)
                store("coupon:deadline", now + DAYS45)
                at_boundary = ttl("coupon:30-days")
                assert DAYS30 - 5 <= at_boundary <= DAYS30, at_boundary
                assert ttl("coupon:30-days-plus-one") is None
                assert ttl("coupon:wrong-45") is None
                absolute = ttl("coupon:deadline")
                assert DAYS45 - 5 <= absolute <= DAYS45, absolute
                assert call(wire, "get coupon:deadline") == "VALUE coupon:deadline 0 4"
                assert line(wire) == "rule" and line(wire) == "END"
                print(f"PASS Memcached {info['version']}: 30-day TTL={at_boundary}; "
                      f"30d+1 and relative 45d miss after STORED; absolute 45d TTL={absolute}")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
