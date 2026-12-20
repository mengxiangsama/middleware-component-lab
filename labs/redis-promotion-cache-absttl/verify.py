from contextlib import contextmanager
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

from redis import Redis
from redis.exceptions import ConnectionError

HERE = Path(__file__).resolve().parent


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"expected {expected!r}, got {actual!r}")


@contextmanager
def instance(binary):
    with tempfile.TemporaryDirectory(prefix="rd-") as root:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with (Path(root) / "output").open("w+b") as log:
            process = subprocess.Popen(
                [binary, "--bind", "127.0.0.1", "--port", str(port), "--protected-mode", "yes",
                 "--save", "", "--appendonly", "no", "--dir", root, "--daemonize", "no"],
                stdout=log, stderr=subprocess.STDOUT,
            )
            client = Redis(host="127.0.0.1", port=port, socket_connect_timeout=1, socket_timeout=2)
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        log.seek(0)
                        raise RuntimeError(log.read().decode("utf-8", "replace"))
                    try:
                        if client.info("server")["process_id"] == process.pid:
                            break
                    except ConnectionError:
                        time.sleep(0.04)
                else:
                    raise RuntimeError("test Redis did not start")
                yield client
            finally:
                client.close()
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def run(source, target):
    capture = (HERE / "capture.lua").read_text()
    restore = (HERE / "restore.lua").read_text()
    key = "promotion:display:1"
    expect(source.eval(capture, 1, key), [])
    source.set(key, "eligible")
    expect(source.eval(capture, 1, key), [])
    source.set(key, "eligible", px=5000)
    deadline, payload = source.eval(capture, 1, key)

    target.restore("unsafe", 0, payload)
    expect(target.pexpiretime("unsafe"), -1)
    expect(target.eval(restore, 1, "safe", deadline, payload), b"RESTORED")
    expect(target.pexpiretime("safe"), deadline)
    expect(target.get("safe"), b"eligible")

    target.set("newer", "new-revision", px=20000)
    newer_deadline = target.pexpiretime("newer")
    expect(target.eval(restore, 1, "newer", deadline, payload), b"TARGET_EXISTS")
    expect((target.get("newer"), target.pexpiretime("newer")), (b"new-revision", newer_deadline))
    expect(target.eval(restore, 1, "bad", -1, payload), b"BAD_DEADLINE")
    expect(target.exists("bad"), 0)

    wait = time.monotonic() + 9
    while source.exists(key) and time.monotonic() < wait:
        time.sleep(0.05)
    expect(source.pexpiretime(key), -2)
    expect(target.pexpiretime("safe"), -2)
    expect(target.get("unsafe"), b"eligible")
    expect(target.eval(restore, 1, "late", deadline, payload), b"EXPIRED")
    expect(target.exists("late"), 0)
    print("RESTORE 0 stays eligible; exact original deadline expires on both instances")
    print("late restore and no-deadline data rejected; newer target remains unchanged")


def interrupted(*_):
    raise SystemExit(143)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    with instance(str(Path(sys.argv[1]).resolve())) as src, instance(str(Path(sys.argv[1]).resolve())) as dst:
        print("Redis", src.info("server")["redis_version"], dst.info("server")["redis_version"])
        run(src, dst)
