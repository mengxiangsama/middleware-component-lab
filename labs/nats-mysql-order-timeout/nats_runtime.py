"""Lifecycle for an isolated, loopback-only JetStream lab instance."""
import socket
import subprocess
import sys
import time
from contextlib import closing, contextmanager


@contextmanager
def start_nats(binary, root, label):
    root.mkdir(exist_ok=True)
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with (root / f"{label}.log").open("w+") as log:
        proc = subprocess.Popen([str(binary), "-a", "127.0.0.1", "-p", str(port),
                                 "-js", "-sd", str(root / "store")],
                                stdout=log, stderr=log)
        try:
            until = time.monotonic() + 12
            while proc.poll() is None and time.monotonic() < until:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.05)
            else:
                raise RuntimeError("local JetStream did not start")
            yield f"nats://127.0.0.1:{port}"
        except BaseException:
            log.seek(0)
            print(log.read()[-3000:], file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
