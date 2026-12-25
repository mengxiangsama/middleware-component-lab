"""Verify two workers updating a Memcached display counter over the text protocol."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep


STOCK = "lab:stock:sku-101"
TTL = 60


def expect(actual, expected, step):
    if actual != expected:
        raise AssertionError(f"{step}: expected {expected!r}, got {actual!r}")


class TextClient:
    def __init__(self, connection, reader):
        self.connection = connection
        self.reader = reader

    def command(self, line, value=None):
        request = line.encode("ascii") + b"\r\n"
        if value is not None:
            request += value + b"\r\n"
        self.connection.sendall(request)
        response = self.reader.readline()
        if not response.endswith(b"\r\n"):
            raise RuntimeError("Incomplete Memcached response")
        return response[:-2].decode("ascii")

    def add_stock(self, count):
        data = str(count).encode("ascii")
        return self.command(f"add {STOCK} 0 {TTL} {len(data)}", data)

    def save_stock(self, count, token=None):
        data = str(count).encode("ascii")
        if token is None:
            return self.command(f"set {STOCK} 0 {TTL} {len(data)}", data)
        return self.command(f"cas {STOCK} 0 {TTL} {len(data)} {token}", data)

    def read_stock(self, with_token=False):
        command = "gets" if with_token else "get"
        header = self.command(f"{command} {STOCK}")
        if header == "END":
            return None
        fields = header.split()
        expect(fields[:3], ["VALUE", STOCK, "0"], "response header")
        expect(len(fields), 5 if with_token else 4, "response header fields")
        size = int(fields[3])
        data = self.reader.read(size + 2)
        expect(data[size:], b"\r\n", "data delimiter")
        expect(self.reader.readline(), b"END\r\n", "response terminator")
        count = int(data[:size])
        return (count, int(fields[4])) if with_token else count


@contextmanager
def connect(socket_path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(4)
        connection.connect(socket_path)
        with connection.makefile("rb") as reader:
            yield TextClient(connection, reader)


def wait_until_ready(server, socket_path):
    deadline = monotonic() + 10
    while monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError(f"Memcached exited at startup with code {server.returncode}")
        try:
            with connect(socket_path) as client:
                return client.command("version")
        except (FileNotFoundError, ConnectionRefusedError):
            sleep(0.05)
    raise RuntimeError("Memcached did not start within 10 seconds")


def verify_updates(a, b):
    # Interleave two independent connections so both reads precede either write.
    expect(a.save_stock(10), "STORED", "initialize stock")
    a_count = a.read_stock()
    b_count = b.read_stock()
    expect((a_count, b_count), (10, 10), "both workers read the initial stock")
    expect(a.save_stock(a_count - 1), "STORED", "A set")
    expect(b.save_stock(b_count - 1), "STORED", "B set")
    expect(a.read_stock(), 9, "unconditional writes lost a decrement")
    print("get + set: both writes returned STORED, final stock = 9")

    expect(a.save_stock(10), "STORED", "reset stock")
    a_count, a_token = a.read_stock(with_token=True)
    b_count, b_token = b.read_stock(with_token=True)
    expect((a_count, b_count), (10, 10), "both workers read the reset stock")
    expect(a_token, b_token, "both workers read the same CAS token")
    expect(a.save_stock(a_count - 1, a_token), "STORED", "A cas")
    expect(b.save_stock(b_count - 1, b_token), "EXISTS", "B stale cas")
    print("gets + cas: same initial token, A returned STORED, B returned EXISTS")

    refreshed_count, refreshed_token = b.read_stock(with_token=True)
    expect(refreshed_count, 9, "B read A's updated stock")
    expect(refreshed_token != b_token, True, "B fetched a fresh CAS token")
    expect(b.save_stock(refreshed_count - 1, refreshed_token), "STORED", "B retry")
    expect(a.read_stock(), 8, "CAS writes applied both decrements")
    print("B refreshed the token and returned STORED on retry, final stock = 8")

    _, last_token = b.read_stock(with_token=True)
    expect(a.command(f"delete {STOCK}"), "DELETED", "invalidate the display key")
    expect(b.save_stock(7, last_token), "NOT_FOUND", "B cas after invalidation")
    expect(b.read_stock(), None, "invalidated key remains absent")
    print("cas after invalidation returned NOT_FOUND, get confirmed cache miss")


def refill(client, snapshot):
    """Use a complete quantity. Never repeat a decrement after a miss."""
    status = client.add_stock(snapshot)
    if status == "STORED":
        return status, snapshot
    expect(status, "NOT_STORED", "competing refill")
    # Eviction between add and get must remain a miss, not an invented zero.
    return status, client.read_stock()


def verify_refill(a, b):
    expect(a.save_stock(10), "STORED", "seed display")
    _, old_token = a.read_stock(with_token=True)
    expect(b.command(f"delete {STOCK}"), "DELETED", "invalidate")
    expect(a.save_stock(9, old_token), "NOT_FOUND", "missing display")
    expect(b.read_stock(), None, "second loader also misses")
    # A has fetched 9. B fetches a later snapshot and finishes first.
    expect(refill(b, 8), ("STORED", 8), "fast loader")
    expect(refill(a, 9), ("NOT_STORED", 8), "slow loader reads winner")
    expect(a.save_stock(9, old_token), "EXISTS", "pre-delete token")
    expect(b.read_stock(), 8, "neither overwrite nor second decrement")
    print("refill: NOT_FOUND -> B STORED 8 -> A NOT_STORED, old CAS EXISTS, final 8")

    # A late stale snapshot can still win an empty key.
    expect(b.command(f"delete {STOCK}"), "DELETED", "invalidate again")
    expect(refill(a, 9), ("STORED", 9), "stale first")
    expect(refill(b, 8), ("NOT_STORED", 9), "add cannot order snapshots")
    expect(a.read_stock(), 9, "stale display")
    print("stale first: A STORED 9 -> B NOT_STORED, final 9")
    # Controlled repair with no competing writer and a fresh source snapshot.
    expect(b.command(f"delete {STOCK}"), "DELETED", "discard stale entry")
    expect(refill(b, 8), ("STORED", 8), "fresh reload")
    expect(a.read_stock(), 8, "repaired display")
    print("isolated repair: DELETED -> fresh STORED, final 8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="memcached", help="Memcached executable")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="memcached-cas-", dir="/tmp") as temp:
        socket_path = str(Path(temp) / "memcached.sock")
        server = subprocess.Popen([args.binary, "-s", socket_path, "-a", "0600", "-U", "0"])
        try:
            print(wait_until_ready(server, socket_path))
            with connect(socket_path) as a, connect(socket_path) as b:
                verify_updates(a, b)
                verify_refill(a, b)
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    main()
