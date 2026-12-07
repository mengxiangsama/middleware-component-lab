from contextlib import closing
import os
import shutil
import socket
import subprocess
import time


def mg(sock, reader, flags, key="sku-000021"):
    sock.sendall(f"mg {key} {flags}\r\n".encode("ascii"))
    head = reader.readline().split()
    if head == [b"EN"]:
        return None, []
    assert head[0] == b"VA", head
    size = int(head[1])
    value = reader.read(size)
    assert len(value) == size and reader.read(2) == b"\r\n"
    return value, head[2:]


def cas(flags):
    token, = [x[1:] for x in flags if x.startswith(b"c")]
    return token.decode("ascii")


def put(sock, reader, key, value, flags):
    sock.sendall(f"ms {key} {len(value)} {flags}\r\n".encode() + value + b"\r\n")
    return reader.readline().strip()


def run(a, b):
    with a.makefile("rb") as ar, b.makefile("rb") as br:
        assert mg(a, ar, "v c") == (None, [])
        first, f = mg(a, ar, "v c N10")
        second, z = mg(b, br, "v c N10")
        assert first == second == b"" and b"W" in f and b"Z" in z and cas(f) == cas(z)
        print("owner W; waiter Z; both hold an empty placeholder, not inventory zero")
        assert put(a, ar, "sku-000021", b"7", "T30 C" + cas(f)) == b"HD"
        assert mg(b, br, "v")[0] == b"7"
        assert put(b, br, "sku-000021", b"2", "T30 C" + cas(z)) == b"EX"
        assert mg(a, ar, "v")[0] == b"7"
        print("winner fills 7; a late stale CAS update is rejected and 7 remains")
        assert put(a, ar, "sold-out", b"0", "T30") == b"HD"
        zero, normal = mg(b, br, "v c N10", "sold-out")
        assert zero == b"0" and b"W" not in normal and b"Z" not in normal
        print("real sold-out value is one-byte '0', not the zero-byte placeholder")


def main():
    program = shutil.which(os.environ.get("MEMCACHED_BIN", "memcached"))
    if not program:
        raise SystemExit("Set MEMCACHED_BIN to a local memcached executable.")
    print(subprocess.check_output([program, "-V"], text=True, timeout=3).strip())
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    child = subprocess.Popen([program, "-l", "127.0.0.1", "-p", str(port), "-U", "0", "-m", "16"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 5
        while True:
            if child.poll() is not None:
                raise RuntimeError(child.stderr.read().decode(errors="replace"))
            try:
                a = socket.create_connection(("127.0.0.1", port), timeout=1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        with closing(a), socket.create_connection(("127.0.0.1", port), timeout=1) as b:
            run(a, b)
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=2)
        child.stderr.close()


if __name__ == "__main__":
    main()
