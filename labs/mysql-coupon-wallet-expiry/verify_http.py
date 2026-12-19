"""Loopback HTTP + real InnoDB. Call only after verify.exercise on its disposable fixture."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import timedelta
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event, Thread
import time

import pymysql

from verify_live import issue, revision
from wallet_http import WalletAPI, WalletView


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        # Synthetic identities for this fixture only. No account in the query string.
        session = self.headers.get("X-Lab-Session")
        account = {"a": 210, "b": 220, "other-login": 210}.get(session)
        if account is None:
            status, body = 401, {"error": "LOGIN_REQUIRED"}
        else:
            status, body = self.server.api.get(session, account, self.path,
                                               self.headers.get("Wallet-Cursor"))
        if self.headers.get("X-Lab-Hold"):
            # Delay the actual wire response after the SQL connection has closed.
            self.server.ready.set()
            if not self.server.release.wait(8):
                raise TimeoutError("response gate")
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@contextmanager
def loopback(cfg):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.api = WalletAPI(cfg, limit=2)
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def get(server, session, path, cursor=None, hold=False):
    headers = {"X-Lab-Session": session}
    if cursor is not None:
        headers["Wallet-Cursor"] = cursor
    if hold:
        headers["X-Lab-Hold"] = "1"
    with closing(HTTPConnection(*server.server_address, timeout=12)) as conn:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        assert response.getheader("Cache-Control") == "no-store"
        return response.status, json.loads(response.read())


def send(server, request, hold=False):
    path = "/wallet/" + request.tab + ("/next" if request.cursor is not None else "")
    return get(server, request.session, path, request.cursor, hold)


@contextmanager
def delayed(server, request):
    server.ready, server.release = Event(), Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        reply = pool.submit(send, server, request, True)
        try:
            assert server.ready.wait(5), "request did not reach gate"
            yield reply
        finally:
            server.release.set()


def ids(items):
    return [number for number, _ in items]


def exercise_http(cfg):
    cfg = {**cfg, "database": "coupon_wallet", "autocommit": True}
    with closing(pymysql.connect(**cfg)) as writer, writer.cursor() as w, loopback(cfg) as server:
        w.execute("INSERT INTO wallet_revision(account_id) VALUES (210),(220)")
        w.execute("SELECT UTC_TIMESTAMP(6)")
        issued = w.fetchone()[0] - timedelta(days=1)
        for number in (43, 42, 41, 40):
            issue(w, 210, number, issued, int(number == 40))
        for number in (85, 84, 83, 82, 81):
            issue(w, 220, number, issued, int(number < 84))

        view = WalletView()

        def apply(request):
            assert view.receive(request, *send(server, request)) == "applied"

        def home():
            apply(view.first("a", "available"))
            assert ids(view.items) == [43, 42] and view.totals == (3, 1) and view.cursor

        home()
        path = "/wallet/available/next"
        conflict = (409, {"error": "REFRESH_REQUIRED"})
        assert get(server, "unknown", path, view.cursor)[0] == 401
        assert get(server, "a", "/wallet/available", view.cursor)[0] == 400
        for session, route, key in [
            ("a", path, None), ("a", path, ""), ("a", path, "unknown"),
            ("b", path, view.cursor), ("other-login", path, view.cursor),
            ("a", "/wallet/history/next", view.cursor),
        ]:
            assert get(server, session, route, key) == conflict

        # Replace only the in-memory adapter. Neither the client nor the DB restarts.
        server.api = WalletAPI(cfg, limit=2)
        lost = view.more()
        with delayed(server, lost) as late:
            retry = view.more()
            assert view.receive(retry, *send(server, retry)) == "refresh"
            assert view.totals is view.cursor is None and not view.items
            home()
            fresh = view.cursor
        assert late.result() == conflict and view.receive(lost, *late.result()) == "ignored"
        assert view.cursor == fresh and ids(view.items) == [43, 42] and view.totals == (3, 1)
        print("PASS HTTP missing/unknown/wrong scope -> 409; store loss -> clear + first; late 409 ignored")

        old = view.more()
        with delayed(server, old) as late:
            writer.begin()
            assert w.execute("UPDATE coupon_issue SET status=1 WHERE account_id=210 AND issue_id=41") == 1
            issue(w, 210, 44, issued)
            writer.commit()
            retry = view.more()
            assert view.receive(retry, *send(server, retry)) == "refresh"
            apply(view.first("a", "available"))
            fresh = view.cursor
        status, body = late.result()
        assert status == 200 and body["items"] == [[41, "AVAILABLE"]]
        assert ids(view.items + body["items"]) == [44, 43, 41]  # counterexample
        assert view.receive(old, status, body) == "ignored"
        assert ids(view.items) == [44, 43] and view.totals == (3, 2) and view.cursor == fresh

        # A superseded response may arrive *before* its identical replacement.
        earlier = view.more()
        buffered = send(server, earlier)
        replacement = view.more()
        assert earlier == replacement and earlier is not replacement
        assert view.receive(earlier, *buffered) == "ignored"
        assert view.pending is replacement and ids(view.items) == [44, 43]
        apply(replacement)
        assert ids(view.items) == [44, 43, 42]

        apply(view.first("a", "available"))
        slow = view.more()
        with delayed(server, slow) as late:
            fast = view.more()
            assert fast == slow and fast is not slow
            result = send(server, fast)
            assert view.receive(fast, *result) == "applied"
            assert view.receive(fast, *result) == "ignored"
        assert late.result() == result and view.receive(slow, *late.result()) == "ignored"
        assert ids(view.items) == [44, 43, 42] and view.cursor is None and view.totals == (3, 2)
        print("PASS HTTP swap -> 409; late 200 [41] ignored; same cursor twice -> [44,43,42] once")

        old = view.first("a", "available")
        with delayed(server, old) as late:
            apply(view.first("b", "history"))
        assert late.result()[0] == 200 and view.receive(old, *late.result()) == "ignored"
        assert ids(view.items) == [83, 82] and view.totals == (2, 3)

        w.execute("""UPDATE coupon_issue SET expires_at=UTC_TIMESTAMP(6) + INTERVAL 3 SECOND
                     WHERE account_id=220 AND issue_id=85""")
        before = revision(w, 220)
        apply(view.first("b", "history"))
        assert ids(view.items) == [83, 82] and view.totals == (2, 3)
        limit = time.monotonic() + 8
        while True:
            w.execute("""SELECT UTC_TIMESTAMP(6) >= expires_at FROM coupon_issue
                         WHERE account_id=220 AND issue_id=85""")
            if w.fetchone()[0]:
                break
            assert time.monotonic() < limit, "expiry clock stalled"
            time.sleep(0.05)
        assert revision(w, 220) == before
        request = view.more()
        assert view.receive(request, *send(server, request)) == "refresh"
        apply(view.first("b", "history"))
        assert view.items == [[85, "EXPIRED"], [83, "USED"]] and view.totals == (1, 4)
        print("PASS HTTP switch ignored old first; no write at expiry -> history 409 -> [85,83], 1/4")
