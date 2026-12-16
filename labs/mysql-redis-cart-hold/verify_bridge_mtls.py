"""Verify one inventory lookup over mTLS on loopback with disposable test identities."""
from contextlib import contextmanager
from http.server import HTTPServer
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread

from bridge import Fence, now, prepare, read_fence, recovery, sweep
from inventory_https import decide_via_service, inventory_handler
from verify import execute


def contexts(work, server_name="inventory", caller="orders"):
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=work, capture_output=True, timeout=10, check=True)

    key = ("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc")
    openssl("req", "-x509", "-new", *key, "-days", "1", "-subj", "/CN=Cart Lab " + server_name + " CA",
            "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-keyout", "ca.key", "-out", "ca.pem")
    for serial, name in enumerate((server_name, caller, "report"), start=1):
        openssl("req", "-new", *key, "-subj", "/CN=" + name,
                "-keyout", name + ".key", "-out", name + ".csr")
        usage = ("serverAuth\nsubjectAltName=IP:127.0.0.1" if name == server_name
                 else "clientAuth\nsubjectAltName=URI:urn:cart-lab:" + name)
        (work / "leaf.ext").write_text("basicConstraints=critical,CA:FALSE\n"
                                       "keyUsage=critical,digitalSignature\n"
                                       "extendedKeyUsage=" + usage + "\n")
        openssl("x509", "-req", "-in", name + ".csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                "-set_serial", str(serial), "-days", "1", "-extfile", "leaf.ext", "-out", name + ".pem")

    def context(name):
        server = name == server_name
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cafile=str(work / "ca.pem"))
        if name:
            ctx.load_cert_chain(work / (name + ".pem"), work / (name + ".key"))
        return ctx

    return context(server_name), context(caller), context("report"), context(None)


@contextmanager
def service_server(tls, handler):
    class Server(HTTPServer):
        handshake_failed = Event()

        def get_request(self):
            sock, addr = super().get_request()
            sock.settimeout(3)
            try:
                return tls.wrap_socket(sock, server_side=True), addr
            except OSError:
                self.handshake_failed.set()
                sock.close()
                raise

    class ObservedHandler(handler):
        def log_request(self, code="-", size="-"):
            self.server.statuses.append(int(code))

    with Server(("127.0.0.1", 0), ObservedHandler) as server:
        server.statuses = []
        worker = Thread(target=server.serve_forever, args=(.05,))
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def inventory_server(tls, reader):
    return service_server(tls, inventory_handler(reader))


def exercise_mtls(a, _b, inventory, orders):
    primary = a | {"database": "boundary_lab"}
    reads = []

    def inventory_read(hold_id):
        reads.append(hold_id)
        return read_fence(primary, hold_id)

    def counts():
        return execute(orders, "SELECT (SELECT COUNT(*) FROM verdict), COUNT(*) FROM booked_order")[0]

    def quantities():
        return execute(inventory, "SELECT state,SUM(qty) FROM reserved GROUP BY state ORDER BY state")

    book, cancel = Fence(1, b"book", 7, 3), Fence(2, b"cancel", 7, 2)
    expiry = now(inventory) + 120000
    execute(inventory, "INSERT INTO reserved VALUES (1,7,3,%s,'CART',NULL),(2,7,2,%s,'CART',NULL)",
            (expiry, expiry))
    with TemporaryDirectory(prefix="cart-identity-") as directory:
        server_tls, order_tls, report_tls, no_identity = contexts(Path(directory))

    assert not Path(directory).exists()
    with inventory_server(server_tls, inventory_read) as service:
        port = service.server_port
        assert decide_via_service(orders, book, "COMMIT", port, no_identity) in ("ACCESS_ERROR", "WAIT")
        assert service.handshake_failed.wait(timeout=3) and not service.statuses
        service.handshake_failed.clear()
        assert decide_via_service(orders, book, "COMMIT", port, report_tls) == "ACCESS_ERROR"
        assert not service.handshake_failed.is_set() and not reads and counts() == (0, 0)
        assert service.statuses == [403]
        print("no client identity: handshake rejected; report service: 403; inventory reads 0")

        inventory.begin()
        try:
            execute(inventory, "UPDATE reserved SET state='FENCED',op=%s WHERE hold_id=1", (book.operation,))
            assert decide_via_service(orders, book, "COMMIT", port, order_tls) == "WAIT"
            assert service.statuses[-1] == 404 and reads == [1] and counts() == (0, 0)
        finally:
            inventory.rollback()
        assert quantities() == (("CART", 5),)
        for f in (book, cancel):
            assert prepare(inventory, f) == "PREPARED"
        # A readable TLS endpoint may still fail to read its own database.
        execute(inventory, "RENAME TABLE reserved TO unavailable")
        try:
            assert decide_via_service(orders, book, "COMMIT", port, order_tls) == "WAIT"
            assert service.statuses[-1] == 503 and counts() == (0, 0)
        finally:
            execute(inventory, "RENAME TABLE unavailable TO reserved")
        for wrong in (book._replace(qty=2), book._replace(member=9),
                      book._replace(operation=b"stale"), book._replace(hold_id=2)):
            assert decide_via_service(orders, wrong, "COMMIT", port, order_tls) == "CONFLICT"
        assert decide_via_service(orders, cancel._replace(qty=3), "ABORT", port, order_tls) == "CONFLICT"
        assert service.statuses == [403, 404, 503] + [200] * 5
        assert quantities() == (("FENCED", 5),) and counts() == (0, 0)

    # A stopped inventory endpoint cannot establish either terminal outcome.
    assert decide_via_service(orders, book, "COMMIT", port, order_tls) == "WAIT"
    assert decide_via_service(orders, cancel, "ABORT", port, order_tls) == "WAIT"
    execute(inventory, "UPDATE reserved SET expires_ms=0")
    assert not sweep(inventory, 1) and not sweep(inventory, 2)
    assert quantities() == (("FENCED", 5),) and counts() == (0, 0)
    print("uncommitted 404 / SQL failure 503: WAIT; mismatched 200: CONFLICT")
    print("stopped endpoint: WAIT; fenced 5, verdicts 0, orders 0")

    with inventory_server(server_tls, inventory_read) as resumed:
        port = resumed.server_port
        reads.clear()
        assert decide_via_service(orders, book, "COMMIT", port, order_tls) == "COMMIT"
        assert decide_via_service(orders, cancel, "ABORT", port, order_tls) == "ABORT"
        assert resumed.statuses == [200, 200] and reads == [1, 2] and counts() == (2, 1)
    # The fixture still reconciles by reading the order primary directly.
    for _ in range(2):
        assert recovery(inventory, orders, book) == "ORDER"
        assert recovery(inventory, orders, cancel) == "FREE"
    assert decide_via_service(orders, book, "ABORT", port, order_tls) == "COMMIT"
    assert decide_via_service(orders, cancel, "COMMIT", port, order_tls) == "ABORT"
    assert decide_via_service(orders, book._replace(qty=1), "COMMIT", port, order_tls) == "CONFLICT"
    assert counts() == (2, 1) and execute(orders, "SELECT op,qty FROM booked_order") == ((b"book", 3),)
    assert quantities() == (("ORDER", 3), ("FREE", 2))
    print("restored: verdicts 2, orders 1, ORDER 3 / FREE 2; terminal replay with endpoint down unchanged")
    print("Python TLS:", ssl.OPENSSL_VERSION)
