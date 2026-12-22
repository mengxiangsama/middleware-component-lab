"""Real curl, loopback HTTP and independent publishers. No credentials or remote services."""
from contextlib import contextmanager
from dataclasses import replace
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

from daily import Approval, current, receive
from refresh import Rejected, refresh

if not __debug__:
    raise RuntimeError("Run without -O; assertions verify the published reports")

V1 = Approval("NORTH", "2026-12-21", 1, (("S-10", 120), ("S-11", 90)))
V2 = replace(V1, revision=2, lines=(("S-10", 150), ("S-11", 60)))
CONFLICT = replace(V2, lines=(("S-10", 60), ("S-11", 150)))
V10 = replace(V2, revision=10, lines=(("S-10", 0),))
EMPTY = replace(V1, day="2026-12-22", lines=())
HEADER = b"shipment_id,freight_cents\n"
OLD = HEADER + b"S-10,120\nS-11,90\n"
NEW = HEADER + b"S-11,60\nS-10,150\n"
SWAP = HEADER + b"S-10,60\nS-11,150\n"
SHORT = HEADER + b"S-10,150\n"
ZERO_FEE = HEADER + b"S-10,0\n"


class Feed(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.calls.append(self.path)
        body, scopes = self.server.routes[self.path]
        if self.path == "/slow":
            self.server.entered.set()
            if not self.server.resume.wait(3):
                self.send_error(503)
                return
        self.send_response(200)
        if self.path != "/unknown-size":
            self.send_header("Content-Length", str(len(body)))
        for scope in scopes:
            self.send_header("X-Report-Scope", scope)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # curl can close an oversized response before the server finishes.
            pass

    def log_message(self, *_):
        pass


@contextmanager
def feed():
    with ThreadingHTTPServer(("127.0.0.1", 0), Feed) as server:
        server.daemon_threads = False
        server.calls = []
        server.routes = {
            "/old": (OLD, [V1.scope]),
            "/new": (NEW, [V2.scope]),
            "/slow": (NEW, [V2.scope]),
            "/swap": (SWAP, [V2.scope]),
            "/short": (SHORT, [V2.scope]),
            "/ten": (ZERO_FEE, [V10.scope]),
            "/empty": (HEADER, [EMPTY.scope]),
        }
        server.base = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(2)
            assert not thread.is_alive()


def rejects(message, function, *args):
    try:
        function(*args)
    except Rejected as error:
        assert message in str(error), error
    else:
        raise AssertionError("missing rejection: " + message)


def committed(folder):
    return {p.name: p.read_bytes() for p in folder.glob("*.csv")}


def verify_delivery(root, server):
    url = server.base
    legacy = root / "legacy.csv"
    legacy.write_bytes(OLD)
    refresh(url + "/short", legacy)
    assert legacy.read_bytes() == SHORT
    refresh(url + "/swap", legacy)
    assert legacy.read_bytes() == SWAP
    print("control: HTTP 200 accepted one missing shipment and two swapped charges")

    rejects("duplicate shipment", Approval, V1.warehouse, V1.day, 1, V1.lines * 2)
    rejects("explicit tuple", Approval, V1.warehouse, V1.day, 1, "")
    rejects("invalid revision", Approval, V1.warehouse, V1.day, True, ())
    rejects("invalid business date", Approval, V1.warehouse, "2026-02-30", 1, ())
    first = receive(root, V1, url + "/old")
    folder = first.parent
    assert current(root, V1).read_bytes() == OLD
    rejects("not ready", current, root, V2)
    cases = [
        (SHORT, "charges differ"),
        (SWAP, "charges differ"),
        (HEADER, "charges differ"),
        (HEADER + b"S-10,150\nS-12,60\n", "charges differ"),
        (NEW + b"S-10,150\n", "duplicate shipment"),
        (HEADER + b"S-10,150\nS-11,6e1\n", "invalid detail"),
        (b"{}", "unexpected CSV header"),
        (HEADER + b"\xff,70", "unreadable CSV"),
    ]
    for body, message in cases:
        server.routes["/bad"] = (body, [V2.scope])
        rejects(message, receive, root, V2, url + "/bad")
    for scopes in ([], [V2.scope, V2.scope], [V1.scope], ["SOUTH/2026-12-21/2"], ["NORTH/2026-12-22/2"]):
        server.routes["/bad"] = (NEW, scopes)
        rejects("report scope", receive, root, V2, url + "/bad")
    # Keep the test boundary independent of the implementation's size setting.
    for route in ("/large", "/unknown-size"):
        server.routes[route] = (b"x" * (1_048_576 + 512), [V2.scope])
        rejects("curl 63", receive, root, V2, url + route)
    assert committed(folder) == {first.name: OLD}
    assert not list(folder.glob(".incoming-*"))
    print("rejected 8 CSV errors, 5 scope errors and 2 oversized bodies; still revision 1")

    second = receive(root, V2, url + "/new")
    assert current(root, V2).read_bytes() == NEW and first.read_bytes() == OLD
    assert receive(root, EMPTY, url + "/empty").read_bytes() == HEADER
    # Same day, different warehouse. Empty needs both an explicit seal and a matching scope.
    south = replace(EMPTY, warehouse="SOUTH", day=V2.day, revision=V2.revision)
    rejects("report scope", receive, root, south, url + "/empty")
    server.routes["/south"] = (HEADER, [south.scope])
    assert receive(root, south, url + "/south").read_bytes() == HEADER
    assert current(root, V2) == second
    rejects("newer revision", current, root, V1)
    n = len(server.calls)
    assert receive(root, replace(V2, lines=V2.lines[::-1]), url + "/new") == second
    rejects("charges differ", receive, root, CONFLICT, url + "/swap")
    assert len(server.calls) == n
    assert committed(folder) == {first.name: OLD, second.name: NEW}
    # An isolated damaged copy must not be trusted on replay.
    damaged = receive(root / "damaged", V2, url + "/new")
    damaged.write_bytes(SWAP)
    rejects("charges differ", current, root / "damaged", V2)
    rejects("charges differ", receive, root / "damaged", V2, url + "/new")
    print("approved zero shipments on next day; prior day 150+60; replay and conflict without HTTP")


def child(mode, directory, base):
    def interrupt(event, args):
        if mode == "before" and event == "os.link":
            os._exit(61)
        if mode == "after" and event == "os.remove" and Path(args[0]).name.startswith(".incoming-"):
            os._exit(62)

    sys.addaudithook(interrupt)
    try:
        if mode == "read":
            current(Path(directory), CONFLICT)
        else:
            receive(Path(directory), V2, base + ("/slow" if mode == "slow" else "/new"))
    except Rejected as exc:
        print(str(exc))
    except BlockingIOError:
        print("busy")
    else:
        print("accepted")


@contextmanager
def worker(mode, root, server):
    script = "import sys; from verify_daily import child; child(*sys.argv[1:])"
    cmd = [sys.executable, "-B", "-c", script, mode, root, server.base]
    with subprocess.Popen(cmd, cwd=Path(__file__).resolve().parent, stdout=subprocess.PIPE, text=True) as proc:
        print("child", mode, proc.pid)
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=3)


def result(proc, status=0):
    out, _ = proc.communicate(timeout=8)
    assert proc.returncode == status, (proc.returncode, out)
    return out.strip()


def contention(root, server):
    # All contenders pass the first local check. Release the slower HTTP response last.
    for label, winner, route, expected, body in (
        ("old", V10, "/ten", "newer revision installed", ZERO_FEE),
        ("same", V2, "/new", "accepted", NEW),
        ("conflict", CONFLICT, "/swap", "shipment charges differ from approval", SWAP),
    ):
        store = root / label
        first = receive(store, V1, server.base + "/old")
        server.entered, server.resume = Event(), Event()
        with worker("slow", store, server) as proc:
            try:
                assert server.entered.wait(4)
                assert current(store, V1) == first
                final = receive(store, winner, server.base + route)
            finally:
                server.resume.set()
            assert result(proc) == expected
        assert current(store, winner) == final
        assert committed(first.parent) == {first.name: OLD, final.name: body}
        assert not list(first.parent.glob(".incoming-*"))
    with (first.parent / ".publish.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for action in ("busy", "read"):
            with worker(action, store, server) as proc:
                assert result(proc) == "busy"
    assert current(store, CONFLICT).read_bytes() == SWAP
    print("cross-process: delayed 2 loses to 10; identical replay accepted; conflict rejected; busy recovered")


def recovery(root, server):
    for mode, status in (("before", 61), ("after", 62)):
        store = root / mode
        first = receive(store, V1, server.base + "/old")
        with worker(mode, store, server) as proc:
            result(proc, status)
        # The killed process left a complete temporary file in both cases.
        orphan, = first.parent.glob(".incoming-*")
        assert orphan.read_bytes() == NEW
        if mode == "before":
            assert current(store, V1) == first
            rejects("not ready", current, store, V2)
        else:
            assert current(store, V2).samefile(orphan)
        count = len(server.calls)
        final = receive(store, V2, server.base + "/new")
        assert len(server.calls) - count == int(mode == "before")
        orphan.unlink()  # Disposable test directory, only after the identified child has exited.
        assert current(store, V2).read_bytes() == NEW
        assert committed(first.parent) == {first.name: OLD, final.name: NEW}
    print("exit before/after link: current=1/2; retry GETs=1/0; both recovered to 2")


if __name__ == "__main__":
    with TemporaryDirectory() as temp, feed() as service:
        print("loopback port", service.server_port)
        folder = Path(temp).resolve()
        verify_delivery(folder, service)
        contention(folder, service)
        recovery(folder, service)
        assert not list(folder.rglob(".incoming-*"))
