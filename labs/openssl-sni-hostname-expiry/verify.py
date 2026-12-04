import os
from pathlib import Path
import socketserver
import ssl
import subprocess
import tempfile
from threading import Thread

TARGET = "ship.warehouse.test"
FALLBACK = "legacy.warehouse.test"


def openssl(*args):
    return subprocess.run(["openssl", *map(str, args)], input="", text=True,
                          capture_output=True, timeout=5, check=False)


def certificate(directory, name):
    cert, key = (directory / f"{name}.{ext}" for ext in ("pem", "key"))
    p = openssl("req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}",
                "-keyout", key, "-out", cert)
    assert p.returncode == 0, p.stderr
    return cert, key


def tls_context(pair):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(*pair)
    return context


def main():
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="openssl-sni-") as temp:
        directory = Path(temp)
        target, fallback = certificate(directory, TARGET), certificate(directory, FALLBACK)
        trust = directory / "trust.pem"
        trust.write_bytes(target[0].read_bytes() + fallback[0].read_bytes())
        default, selected = tls_context(fallback), tls_context(target)

        def choose(context_socket, hostname, _current):
            if hostname == TARGET:
                context_socket.context = selected

        default.set_servername_callback(choose)

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.settimeout(2)
                try:
                    with default.wrap_socket(self.request, server_side=True) as tls:
                        tls.recv(256)
                except (ssl.SSLError, OSError):
                    pass  # negative controls intentionally end the handshake

        with socketserver.TCPServer(("127.0.0.1", 0), Handler) as listener:
            worker = Thread(target=listener.serve_forever, daemon=True)
            worker.start()
            try:
                address = f"127.0.0.1:{listener.server_address[1]}"

                def verify(service_name, expected, *, trust_path=trust):
                    sni = ["-servername", service_name] if service_name else ["-noservername"]
                    return openssl("s_client", "-brief", "-connect", address, *sni,
                                   "-CAfile", trust_path, "-verify_hostname", expected,
                                   "-verify_return_error")

                p = verify(TARGET, TARGET)
                assert p.returncode == 0 and "Verification: OK" in p.stderr, p.stderr
                p = verify(None, TARGET)
                assert p.returncode != 0 and "hostname mismatch" in p.stderr, p.stderr
                p = verify(None, FALLBACK)
                assert p.returncode == 0 and "Verification: OK" in p.stderr, p.stderr
                p = verify(TARGET, TARGET, trust_path=fallback[0])
                assert p.returncode != 0 and "self-signed certificate" in p.stderr, p.stderr

                assert openssl("x509", "-in", target[0], "-noout", "-checkend", "86400").returncode == 0
                assert openssl("x509", "-in", target[0], "-noout", "-checkend", "259200").returncode != 0
            finally:
                listener.shutdown()
                worker.join(timeout=3)
                assert not worker.is_alive()
    print("SNI and host verified; no-SNI selects fallback; wrong trust refused; 1-day OK, 3-day expiry alert")


if __name__ == "__main__":
    main()
