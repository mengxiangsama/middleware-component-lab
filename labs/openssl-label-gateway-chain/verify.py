from contextlib import contextmanager
from pathlib import Path
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

HOST = "label-gateway.lab.invalid"


def openssl(base, *args):
    return subprocess.run(["openssl", *args], cwd=base, capture_output=True, text=True, timeout=8, check=True)


def certificates(base):
    def key(name):
        openssl(base, "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                "-out", f"{name}.key")

    def req(name, cn):
        openssl(base, "req", "-new", "-key", f"{name}.key", "-out", f"{name}.csr", "-subj", f"/CN={cn}")

    def sign(name, issuer, serial, ext):
        (base / f"{name}.ext").write_text(ext)
        openssl(base, "x509", "-req", "-in", f"{name}.csr", "-CA", f"{issuer}.pem",
                "-CAkey", f"{issuer}.key", "-set_serial", str(serial), "-days", "1",
                "-extfile", f"{name}.ext", "-out", f"{name}.pem")

    key("root")
    openssl(base, "req", "-new", "-x509", "-key", "root.key", "-days", "1", "-out", "root.pem",
            "-subj", "/CN=Lab Root", "-addext", "basicConstraints=critical,CA:TRUE,pathlen:1",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    key("intermediate")
    req("intermediate", "Lab Intermediate")
    sign("intermediate", "root", 11,
         "basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n")
    key("leaf")
    req("leaf", HOST)
    sign("leaf", "intermediate", 21,
         f"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
         f"extendedKeyUsage=serverAuth\nsubjectAltName=DNS:{HOST}\n")
    (base / "fullchain.pem").write_bytes(
        (base / "leaf.pem").read_bytes() + (base / "intermediate.pem").read_bytes()
    )


@contextmanager
def server(base, chain):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(base / chain, base / "leaf.key")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(4)
        confirmed = []

        def serve():
            (conn, _) = listener.accept()
            with conn:
                conn.settimeout(3)
                try:
                    with ctx.wrap_socket(conn, server_side=True) as tls:
                        tls.sendall(b"label:000031")
                    confirmed.append(True)
                except ssl.SSLError:
                    confirmed.append(False)

        t = Thread(target=serve)
        t.start()
        try:
            yield listener.getsockname()[1], confirmed
        finally:
            t.join(timeout=5)
            assert not t.is_alive() and len(confirmed) == 1, confirmed


def connect(base, port, hostname):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(base / "root.pem")
    assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
    with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
        with ctx.wrap_socket(sock, server_hostname=hostname) as tls:
            with tls.makefile("rb") as stream:
                return stream.read()


with TemporaryDirectory(prefix="openssl-label-chain-") as d:
    base = Path(d)
    certificates(base)
    good = openssl(base, "verify", "-CAfile", "root.pem", "-no-CApath", "-no-CAstore",
                   "-untrusted", "intermediate.pem", "-verify_hostname", HOST, "leaf.pem")
    assert good.stdout.strip() == "leaf.pem: OK", good
    with server(base, "leaf.pem") as (port, outcome):
        try:
            connect(base, port, HOST)
            raise AssertionError("leaf-only served chain passed")
        except ssl.SSLCertVerificationError as exc:
            assert exc.verify_code == 20, (exc.verify_code, exc.verify_message)
    assert outcome == [False]
    with server(base, "fullchain.pem") as (port, outcome):
        assert connect(base, port, HOST) == b"label:000031"
    assert outcome == [True]
    with server(base, "fullchain.pem") as (port, outcome):
        try:
            connect(base, port, "other.lab.invalid")
            raise AssertionError("wrong host passed")
        except ssl.SSLCertVerificationError as exc:
            assert exc.verify_code == 62, (exc.verify_code, exc.verify_message)
    assert outcome == [False]
    print(f"PASS {ssl.OPENSSL_VERSION}: offline chain OK, served leaf only error 20, fullchain returns label, wrong hostname error 62")
