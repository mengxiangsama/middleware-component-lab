import concurrent.futures
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile


CONFIG = Path(__file__).resolve().with_name("ca.cnf")
OP = shutil.which("openssl")


def run(work, *arguments):
    p = subprocess.run(
        [OP, *arguments], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=10, text=True, check=False,
    )
    if p.returncode:
        raise RuntimeError(f"OpenSSL {arguments[0]}: {p.stderr}")
    return p.stdout.strip()


def prepare(work):
    (work / "issued").mkdir()
    (work / "index.txt").touch()
    for name in ("serial", "crlnumber"):
        (work / name).write_text("1000\n", encoding="ascii")
    shutil.copyfile(CONFIG, work / "ca.cnf")
    run(work, "req", "-new", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-noenc", "-days", "2", "-subj", "/CN=Disposable Lab CA",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-keyout", "ca.key", "-out", "ca.pem")
    for name, extension in [("gateway", "server_cert"), ("active-test", "client_cert"),
                            ("retired-test", "client_cert")]:
        run(work, "req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc",
            "-subj", "/CN=" + name, "-keyout", name + ".key", "-out", name + ".csr")
        run(work, "ca", "-batch", "-notext", "-config", "ca.cnf", "-extensions", extension,
            "-in", name + ".csr", "-out", name + ".pem")
    run(work, "ca", "-config", "ca.cnf", "-revoke", "retired-test.pem", "-crl_reason", "cessationOfOperation")
    run(work, "ca", "-config", "ca.cnf", "-gencrl", "-out", "clients.crl")
    (work / "trust-with-crl.pem").write_bytes(
        (work / "ca.pem").read_bytes() + (work / "clients.crl").read_bytes()
    )


def check(work, name, enable, load_crl, expected):
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = server.maximum_version = ssl.TLSVersion.TLSv1_2
    server.load_cert_chain(work / "gateway.pem", work / "gateway.key")
    server.load_verify_locations(cafile=str(work / ("trust-with-crl.pem" if load_crl else "ca.pem")))
    server.verify_mode = ssl.CERT_REQUIRED
    if enable:
        server.verify_flags |= ssl.VERIFY_CRL_CHECK_LEAF
    client = ssl.create_default_context(cafile=str(work / "ca.pem"))
    client.minimum_version = client.maximum_version = ssl.TLSVersion.TLSv1_2
    client.load_cert_chain(work / (name + ".pem"), work / (name + ".key"))

    def serve(listener):
        with listener.accept()[0] as incoming:
            incoming.settimeout(3)
            try:
                with server.wrap_socket(incoming, server_side=True) as tls:
                    assert tls.getpeercert()["subject"] == ((("commonName", name),),)
                    tls.sendall(b"label-read-ok")
                    return 0
            except ssl.SSLCertVerificationError as error:
                return error.verify_code

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(serve, listener)
            try:
                with socket.create_connection(listener.getsockname(), timeout=3) as wire:
                    with client.wrap_socket(wire, server_hostname="127.0.0.1") as tls:
                        with tls.makefile("rb") as stream:
                            assert stream.read(len(b"label-read-ok")) == b"label-read-ok"
                        reply = True
            except ssl.SSLError:
                reply = False
            code = result.result(timeout=4)
    assert code == expected and reply == (expected == 0), (code, reply, expected)
    print(f"{name}, CRL check={enable}, list loaded={load_crl}: verify_code={code}, label reply={reply}")


def main():
    if not OP:
        raise SystemExit("OpenSSL is required")
    with tempfile.TemporaryDirectory(prefix="scanner-mtls-") as directory:
        work = Path(directory)
        print(run(work, "version"))
        print("Python SSL:", ssl.OPENSSL_VERSION)
        prepare(work)
        check(work, "retired-test", False, True, 0)
        check(work, "active-test", True, True, 0)
        check(work, "retired-test", True, True, 23)
        check(work, "active-test", True, False, 3)
    print("PASS")


if __name__ == "__main__":
    main()
