"""Run the Java reader through an isolated NGINX, verifying both sides of every GET."""
from pathlib import Path
import subprocess
import sys
import time

from verify import Stock, local_origin, proxy


class Inventory(Stock):
    def do_GET(self):
        sku = self.path.rsplit("/", 1)[-1]
        primary = self.server.name == "primary"
        if sku == "slow" and primary:
            time.sleep(0.7)  # Send no headers until after the narrow switch window.
        if sku in ("primary", "healthy"):
            status, data = 200, b"42"
        elif sku == "gone":
            status, data = 404, b"SKU_NOT_FOUND"
        elif not primary and sku in ("slow", "empty", "wait", "probe"):
            status, data = 200, b"0" if sku in ("empty", "probe") else b"7"
        else:
            status, data = 503, b"unavailable"
        self.server.records.append((self.path, status))
        self.send_response(status)
        if primary and sku == "wait":
            self.send_header("Retry-After", "30")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def verify(root, primary, backup):
    expected = [
        ("/stock/layered", [503, 503]),
        ("/stock/layered", [503, 503]),
        ("/stock/first", [503, 503]),
        ("/stock/second", [503, 503]),
        ("/stock/probe", [503, 200]),
        ("/stock/probe", [503, 200]),
        ("/stock/primary", [200]),
        ("/stock/empty", [503, 200]),
        ("/stock/gone", [404]),
        ("/stock/slow", [503]),
        ("/stock/healthy", [200]),
        ("/stock/wait", [503, 200]),
        ("/wide/slow", [503, 200]),
        ("/respect/wait", [503]),
    ]
    for index, origin in enumerate((primary, backup)):
        wanted = [(uri, seq[index]) for uri, seq in expected if len(seq) > index]
        require(origin.records == wanted, f"{origin.name} received {origin.records!r}")

    rows = (root / "logs/attempts.log").read_text().splitlines()
    require(len(rows) == len(expected), f"Unexpected proxy log: {rows!r}")
    peers = [f"127.0.0.1:{origin.server_port}" for origin in (primary, backup)]
    for row, (uri, seq) in zip(rows, expected):
        path, final, codes, addresses, seconds, retry_after = row.split("|")
        require(path == uri and int(final) == seq[-1], row)
        require(codes == ", ".join(map(str, seq)), row)
        require(addresses == ", ".join(peers[:len(seq)]), row)
        require(retry_after == ("30" if uri == "/respect/wait" else "-"), row)
        print(f"{path} upstream=[{codes}] final={final} retry_after={retry_after} seconds={seconds}")
        if uri.endswith("/slow"):
            elapsed = float(seconds.split(", ")[0])
            require(elapsed >= 0.5, f"Expected delayed headers: {row}")
            if uri == "/wide/slow":
                require(elapsed < 1.3, f"Wide switch window already elapsed: {row}")

    print(f"verified proxy={len(rows)} primary={len(primary.records)} backup={len(backup.records)}")


def run(binary, root, java, classpath):
    with local_origin("primary", Inventory) as primary, local_origin("backup", Inventory) as backup:
        primary.records, backup.records = [], []
        with proxy(binary, root, primary.server_port, backup.server_port, "reader.conf.template") as port:
            subprocess.run([java, "-cp", classpath, "ProxyReadDemo", str(port)],
                           check=True, timeout=30)
        # The foreground proxy has exited. No in-flight writes to its access log remain.
        verify(root, primary, backup)


if __name__ == "__main__":
    run(str(Path(sys.argv[1]).resolve()), Path(sys.argv[2]).resolve(), *sys.argv[3:])
