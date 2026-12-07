"""Inspect HTTPX redirection against two isolated loopback origins."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

import httpcore
import httpx

ORDER = b'{"shipmentId":"000021","operation":"label-preview"}'
FAKE_AUTH = "Bearer loopback-fixture"
records = []
guard = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self.handle_stage()

    def do_POST(self):
        self.handle_stage()

    def handle_stage(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        with guard:
            records.append((self.server.stage, self.path, self.command,
                            body, self.headers.get("Authorization")))
        code, location = self.server.routes.get(self.path, (204, None))
        self.send_response(code)
        if location is not None:
            self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, _format, *_args):
        pass


@contextmanager
def origin(stage, routes):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.stage = stage
        server.routes = routes
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=2)
            assert not thread.is_alive()


with origin("other", {}) as second:
    rules = {
        "/switch-302": (302, "/labels"),
        "/keep-307": (307, "/labels"),
        "/other-307": (307, second + "/labels"),
    }
    with origin("initial", rules) as first, httpx.Client(trust_env=False, timeout=3) as client:
        headers = {"Authorization": FAKE_AUTH, "Content-Type": "application/json"}

        def run(path, follow=None):
            with guard:
                records.clear()
            kwargs = {} if follow is None else {"follow_redirects": follow}
            res = client.post(first + path, headers=headers, content=ORDER, **kwargs)
            with guard:
                seen = list(records)
            assert seen[0] == ("initial", path, "POST", ORDER, FAKE_AUTH), seen
            return res, seen[1:]

        stopped, received = run("/other-307")
        assert stopped.status_code == 307 and not stopped.history and received == []

        old_redirect, received = run("/switch-302", True)
        assert old_redirect.status_code == 204 and [r.status_code for r in old_redirect.history] == [302]
        assert received == [("initial", "/labels", "GET", b"", FAKE_AUTH)], received

        same_target, received = run("/keep-307", True)
        assert same_target.status_code == 204 and [r.status_code for r in same_target.history] == [307]
        assert received == [("initial", "/labels", "POST", ORDER, FAKE_AUTH)], received

        other_target, received = run("/other-307", True)
        assert other_target.status_code == 204 and [r.status_code for r in other_target.history] == [307]
        assert received == [("other", "/labels", "POST", ORDER, None)], received

print(f"PASS HTTPX {httpx.__version__} (httpcore {httpcore.__version__}): "
      "default no follow; 302 GET empty; 307 POST body; other origin no auth but body retained")
