import csv
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import threading

import httpx

REPORT = ("tracking,warehouse,units\n" + "".join(
    f"{i:06},east-warehouse,{i % 5 + 1}\n" for i in range(21, 101)
)).encode("utf-8")
PACKED = gzip.compress(REPORT, mtime=0)


class BudgetExceeded(ValueError):
    pass


def receive(client, url, encoding, cap):
    if cap < 0:
        raise ValueError("non-negative decoded size budget required")
    accepted = bytearray()
    with client.stream("GET", url, headers={"Accept-Encoding": encoding}) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(chunk_size=128):
            if len(chunk) > cap - len(accepted):
                raise BudgetExceeded("decoded report exceeds import budget")
            accepted.extend(chunk)
        return bytes(accepted)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/report.csv":
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        compressed = self.headers.get("Accept-Encoding") == "gzip"
        contents = PACKED if compressed else REPORT
        self.send_response(200)
        self.send_header("Content-Type", "text/csv")
        self.send_header("Content-Length", str(len(contents)))
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(contents)


def inspect(client, url, encoding, raw_expected):
    with client.stream("GET", url, headers={"Accept-Encoding": encoding}) as response:
        response.raise_for_status()
        wire = b"".join(response.iter_raw())
        assert int(response.headers["content-length"]) == len(wire)
        assert wire == raw_expected
        return len(wire)


def main():
    print(f"HTTPX {httpx.__version__}")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        t.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            with httpx.Client(timeout=2, trust_env=False) as client:
                url = base + "/report.csv"
                raw_size = inspect(client, url, "gzip", PACKED)
                plain_size = inspect(client, url, "identity", REPORT)
                assert raw_size < plain_size
                print(f"wire gzip={raw_size}, identity={plain_size}, decoded={len(REPORT)} bytes")
                cap = len(REPORT) - 1
                assert raw_size < cap
                for name in ("identity", "gzip"):
                    old = b"cached warehouse report"
                    current = old
                    try:
                        current = receive(client, url, name, cap)
                    except BudgetExceeded:
                        pass
                    else:
                        raise AssertionError("an over-budget report was returned")
                    assert current == old
                    complete = receive(client, url, name, len(REPORT))
                    assert complete == REPORT
                    rows = list(csv.DictReader(io.StringIO(complete.decode("utf-8"))))
                    units = sum(int(row["units"]) for row in rows)
                    assert (len(rows), units, rows[0]["tracking"]) == (80, 240, "000021")
                    print(f"{name}: cap one byte short refused; exact cap accepts 80 rows / 240 units")
                try:
                    receive(client, base + "/unavailable", "gzip", len(REPORT))
                except httpx.HTTPStatusError as error:
                    assert error.response.status_code == 503
                else:
                    raise AssertionError("non-200 report was returned")
        finally:
            server.shutdown()
            t.join(timeout=3)
            assert not t.is_alive(), "fixture server did not stop"
    print("PASS")


if __name__ == "__main__":
    main()
