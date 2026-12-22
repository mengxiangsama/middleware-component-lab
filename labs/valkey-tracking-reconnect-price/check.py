"""Two actual RESP3 tracking sessions around a forced local disconnect."""
from contextlib import ExitStack, contextmanager
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

A, B = b"price:000021", b"price:000042"


class Peer:
    def __init__(self, conn, stream):
        self.conn, self.stream = conn, stream

    def read(self):
        line = self.stream.readline()
        if not line:
            raise EOFError("connection closed")
        tag, value = line[:1], line[1:-2]
        if tag == b"+":
            return value
        if tag == b":":
            return int(value)
        if tag in (b"$", b"="):
            n = int(value)
            if n < 0:
                return None
            data = self.stream.read(n + 2)
            assert len(data) == n + 2 and data.endswith(b"\r\n")
            if tag == b"=":
                assert data.startswith(b"txt:")
                return data[4:-2]
            return data[:-2]
        if tag == b"_":
            return None
        if tag in (b"*", b">", b"%"):
            return [self.read() for _ in range(int(value) * (2 if tag == b"%" else 1))]
        raise RuntimeError(f"unexpected RESP3 frame: {line!r}")

    def cmd(self, *args):
        items = [a if isinstance(a, bytes) else str(a).encode() for a in args]
        self.conn.sendall(b"*%d\r\n" % len(items) + b"".join(
            b"$%d\r\n" % len(a) + a + b"\r\n" for a in items))
        return self.read()


@contextmanager
def connect(port, tracking=False):
    with socket.create_connection(("127.0.0.1", port), timeout=3) as conn:
        with conn.makefile("rb") as stream:
            peer = Peer(conn, stream)
            peer.cmd("HELLO", 3)
            if tracking:
                assert peer.cmd("CLIENT", "TRACKING", "ON") == b"OK"
            yield peer


def verify(port, writer):
    local = {}
    with connect(port, tracking=True) as first:
        for key, price in ((A, b"19900"), (B, b"5000")):
            assert writer.cmd("SET", key, price) == b"OK"
            local[key] = first.cmd("GET", key)
        assert local == {A: b"19900", B: b"5000"}
        assert writer.cmd("SET", B, "5500") == b"OK"
        assert first.read() == [b"invalidate", [B]]
        local.pop(B)
        local[B] = first.cmd("GET", B)
        assert local[B] == b"5500"
        unguarded = local.copy()

        assert writer.cmd("CLIENT", "KILL", "ID", first.cmd("CLIENT", "ID")) == 1
        try:
            first.read()
        except EOFError:
            local.clear()  # before enabling any cache hits from a new session
        else:
            raise AssertionError("expected actual tracker disconnect")
    assert local == {}
    assert writer.cmd("SET", A, "21900") == b"OK"
    assert writer.cmd("SET", B, "5900") == b"OK"
    # Without healthy tracking, use an authoritative non-caching read or fail.
    assert writer.cmd("GET", A) == b"21900"
    assert local == {}
    assert unguarded == {A: b"19900", B: b"5500"}
    print("on disconnect: naive ¥199/¥55 remain; clearing then bypass sees ¥219")

    with connect(port, tracking=True) as second:
        # PING receives no replay of the invalidations sent during disconnect.
        assert second.cmd("PING") == b"PONG"
        for key in (A, B):
            local[key] = second.cmd("GET", key)
        assert local == {A: b"21900", B: b"5900"}
        assert writer.cmd("SET", A, "23900") == b"OK"
        assert second.read() == [b"invalidate", [A]]
        del local[A]
        local[A] = second.cmd("GET", A)
        assert local == {A: b"23900", B: b"5900"}
        print("reconnect with tracking: ¥219/¥59; new push updates only A to ¥239")


def main(binary):
    with TemporaryDirectory(prefix="valkey-tracking-") as tmp:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with (Path(tmp) / "server.log").open("w+") as log:
            proc = subprocess.Popen([binary, "--bind", "127.0.0.1", "--port", str(port),
                                     "--protected-mode", "yes", "--save", "", "--appendonly", "no",
                                     "--dir", tmp], stdout=log, stderr=log)
            try:
                deadline = monotonic() + 8
                while True:
                    with ExitStack() as stack:
                        try:
                            writer = stack.enter_context(connect(port))
                        except ConnectionRefusedError:
                            if monotonic() >= deadline or proc.poll() is not None:
                                raise
                            sleep(.03)
                            continue
                        info = writer.cmd("INFO", "server").splitlines()
                        assert f"process_id:{proc.pid}".encode() in info
                        assert b"valkey_version:8.1.12" in info
                        verify(port, writer)
                        break
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def interrupted(signum, _frame):
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable verification assertions")
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupted)
    main(sys.argv[1])
