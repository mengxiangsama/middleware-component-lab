"""Real HTTP + isolated Redis processes. No mocks, Docker or external accounts."""
import argparse
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import platform
import secrets
import shutil
import sqlite3
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

import redis
import app
from active_sessions import ActiveSessions
from fault_relay import ReplyDroppingRelay


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def request(port, method, path, token=None, payload=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request(method, path, body=json.dumps(payload) if payload else None, headers=headers)
        response = conn.getresponse()
        body = response.read()
        require(response.getheader("Set-Cookie") is None, "Bearer API unexpectedly changed a cookie")
        if response.status == 401:
            require(response.getheader("WWW-Authenticate") == "Bearer", "401 challenge missing")
        return response.status, json.loads(body) if body else None
    finally:
        conn.close()


def run(binary):
    process = server = None
    with TemporaryDirectory(prefix="mcl-session-outage-data-") as temp:
        root = Path(temp)
        data, empty = root / "retained", root / "empty"
        data.mkdir()
        empty.mkdir()
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            redis_port = candidate.getsockname()[1]
        store = app.client(redis_port)

        def start(directory):
            log = (directory / "redis.log").open("a")
            child = subprocess.Popen([str(binary), "--bind", "127.0.0.1", "--port", str(redis_port),
                                      "--dir", str(directory), "--save", "", "--appendonly", "no",
                                      "--protected-mode", "yes"], stdout=log, stderr=subprocess.STDOUT)
            log.close()
            try:
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and child.poll() is None:
                    try:
                        if store.ping():
                            require(store.info("server")["process_id"] == child.pid,
                                    "Redis port belongs to another process; aborting without writes")
                            print(f"Owned redis pid={child.pid} loopback={redis_port}")
                            return child
                    except redis.RedisError:
                        time.sleep(0.05)
                raise RuntimeError("Redis did not start; see isolated process log")
            except BaseException:
                stop(child)
                raise

        try:
            process = start(data)
            print("Environment:", platform.platform(), "Python", platform.python_version(),
                  "redis-py", redis.__version__, "Redis", store.info("server")["redis_version"])
            user, password = "buyer-" + secrets.token_hex(6), secrets.token_urlsafe(24)
            credentials = {"username": user, "password": password}
            server = app.create_server(redis_port, user, password, ttl=120)
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            http_port = server.server_port
            require(request(http_port, "GET", "/me")[0] == 401, "unauthenticated read")
            code, logged = request(http_port, "POST", "/login", payload=credentials)
            require(code == 200, "login failed")
            token = logged["token"]
            key = app.session_key(token)
            require(0 < store.ttl(key) <= 120, "session TTL missing")
            require(request(http_port, "GET", "/me", token) == (200, {"user": user}), "valid token rejected")
            require(store.save(), "controlled snapshot failed")
            stop(process)
            for method, path in [("GET", "/me"), ("POST", "/login"), ("POST", "/logout")]:
                before = time.monotonic()
                code, body = request(http_port, method, path, token, credentials if path == "/login" else None)
                require(code == 503 and body["retry"] is True and "token" not in body,
                        f"outage was misclassified for {path}")
                require(time.monotonic() - before < 2, "failure exceeded request budget")
            print("PASS outage: /me=503, /login=503, /logout=503; no issued token or Set-Cookie; each <2s")
            process = start(data)
            require(request(http_port, "GET", "/me", token) == (200, {"user": user}), "retained session did not resume")
            print("PASS retained snapshot: same bearer token returns 200 after restart")
            require(request(http_port, "POST", "/logout", token)[0] == 204, "outage logout retry failed")
            require(request(http_port, "POST", "/logout", token)[0] == 204, "logout repeat failed")
            require(request(http_port, "GET", "/me", token)[0] == 401, "logout retry did not revoke token")
            print("PASS outage logout recovery: same token retry=204, repeated retry=204, /me=401")
            code, logged = request(http_port, "POST", "/login", payload=credentials)
            require(code == 200, "data-loss control login failed")
            loss_token = logged["token"]
            require(request(http_port, "GET", "/me", loss_token)[0] == 200, "data-loss control was not valid")
            require(store.exists(app.session_key(loss_token)), "data-loss control missing from Redis")
            stop(process)
            process = start(empty)
            require(request(http_port, "GET", "/me", loss_token)[0] == 401, "lost session accepted")
            code, logged = request(http_port, "POST", "/login", payload=credentials)
            require(code == 200 and logged["token"] != loss_token, "new login did not recreate session")
            replacement = logged["token"]
            require(request(http_port, "GET", "/me", replacement)[0] == 200, "new session unusable")
            require(request(http_port, "POST", "/logout", replacement)[0] == 204, "logout failed")
            require(request(http_port, "POST", "/logout", replacement)[0] == 204, "logout retry not idempotent")
            require(request(http_port, "GET", "/me", replacement)[0] == 401, "logged-out token accepted")
            print("PASS empty store: old token=401; new login=200; logout and repeated logout=204; old token=401")
            code, logged = request(http_port, "POST", "/login", payload=credentials)
            require(code == 200, "TTL test login failed")
            expiring = logged["token"]
            require(store.expire(app.session_key(expiring), 1), "shorten isolated TTL")
            deadline = time.monotonic() + 4
            while store.exists(app.session_key(expiring)) and time.monotonic() < deadline:
                time.sleep(0.05)
            require(request(http_port, "GET", "/me", expiring)[0] == 401, "expired session accepted")
            print("PASS actual Redis expiry: shortened 1s TTL -> /me=401")
            for hold_open in (False, True):
                verify_replies(redis_port, store, credentials, hold_open=hold_open)
            verify_relay_cleanup(redis_port)
            stop(process)
            verify_restore(root, start, redis_port, store, credentials)
        finally:
            if server:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()
                server.store.close()
            stop(process)
            store.close()
        require(process is None or process.poll() is not None, "test Redis still running")
    print("CLEANUP: test HTTP thread and Redis processes stopped; temporary data directories and ledgers removed")


@contextmanager
def endpoint(redis_port, credentials, ledger=None, *, store=None):
    server = app.create_server(redis_port, credentials["username"], credentials["password"],
                               ttl=120, ledger=ledger, store=store)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
        server.store.close()
        require(not thread.is_alive(), "snapshot HTTP thread still running")


def verify_restore(root, start, redis_port, store, credentials):
    """All sessions below belong to the same synthetic account. Only restore owned files."""
    original, restored = root / "source", root / "restore"
    original.mkdir()
    restored.mkdir()
    database = root / "active.db"
    prior = root / "older.db"
    ledger = ActiveSessions.create(database)
    user = credentials["username"]

    def login(port):
        status, body = request(port, "POST", "/login", payload=credentials)
        require(status == 200 and body["expires_in"] == 120, "snapshot setup login")
        require(request(port, "GET", "/me", body["token"]) == (200, {"user": user}), "initial read")
        return body["token"]

    def checked(token):
        return app.session_key(token, guarded=True)

    def read(port, token, status):
        code, body = request(port, "GET", "/me", token)
        require(code == status and (body == {"user": user} if status == 200 else "user" not in body),
                "wrong restored identity or status")

    def logout(port, token, status):
        code, body = request(port, "POST", "/logout", token)
        require(code == status and (body is None if status == 204 else
                body == {"error": "logout_unconfirmed", "retry": True}), "wrong logout result")

    process = start(original)
    try:
        with endpoint(redis_port, credentials) as plain, endpoint(redis_port, credentials, ledger) as guarded:
            control = login(plain)
            a, b, pending = (login(guarded) for _ in range(3))
            keys = [app.session_key(control), checked(a), checked(b), checked(pending)]
            require(len(set(keys)) == 4 and store.mget(keys) == [user] * 4, "initial sessions")
            require(store.save(), "snapshot before logout")
            shutil.copyfile(original / "dump.rdb", restored / "dump.rdb")
            with ledger.connection() as source, closing(sqlite3.connect(prior)) as snapshot:
                source.backup(snapshot)

            # The approved session created after SAVE will not be in the restored RDB.
            newer = login(guarded)
            for port, token, key in [(plain, control, keys[0]), (guarded, a, keys[1])]:
                logout(port, token, 204)
                require(store.get(key) is None, "logout did not remove Redis key")
                read(port, token, 401)
            require(not ledger.allows(checked(a), user) and ledger.allows(checked(b), user),
                    "logout must affect only A")
            read(guarded, b, 200)
            stop(process)
            read(guarded, b, 503)
            logout(guarded, pending, 503)
            require(not ledger.allows(checked(pending), user), "revocation did not commit first")
    finally:
        stop(process)

    process = start(restored)
    try:
        require(store.mget(keys) == [user] * 4 and all(0 < store.pttl(k) <= 120000 for k in keys),
                "test requires four live entries in the pre-logout RDB")
        print("SQLite", sqlite3.sqlite_version, "restored live Redis sessions=4")
        current = ActiveSessions(database)
        with endpoint(redis_port, credentials) as plain, endpoint(redis_port, credentials, current) as guarded:
            read(plain, control, 200)
            read(plain, b, 401)
            read(guarded, control, 401)
            read(guarded, a, 401)
            read(guarded, b, 200)
            print("PASS restore: Redis-only logout=204, before restore=401, old RDB=200")
            print("PASS selective logout: old RDB + current SQLite, A=401, B=200, namespaces isolated")

            require(current.allows(checked(newer), user) and store.get(checked(newer)) is None,
                    "expected an approval without a Redis key after snapshot restore")
            read(guarded, newer, 401)
            require(store.get(checked(newer)) is None, "a read must not recreate a session")
            logout(guarded, newer, 204)
            print("PASS ledger alone: Redis offline=503, newer login missing from RDB=401, no recreation")

            # Negative control: reverting both stores removes the independent evidence.
            with endpoint(redis_port, credentials, ActiveSessions(prior)) as stale:
                read(stale, a, 200)
            print("PASS rollback limit: old RDB + old SQLite, A=200")

            read(guarded, pending, 401)
            logout(guarded, pending, 204)
            logout(guarded, pending, 204)
            require(store.get(checked(pending)) is None, "retry must clean up the restored key")
            read(guarded, b, 200)
            print("PASS partial logout: Redis down=503, restored session denied, retries=204/204, B=200")

            with current.connection() as lock:
                lock.execute("BEGIN EXCLUSIVE")
                try:
                    read(guarded, b, 503)
                    logout(guarded, b, 503)
                    before = set(store.scan_iter("lab:checked-session:*"))
                    status, body = request(guarded, "POST", "/login", payload=credentials)
                    require(status == 503 and body.get("retry") and "token" not in body,
                            "partial grant must not issue a credential")
                    extra = set(store.scan_iter("lab:checked-session:*")) - before
                    require(len(extra) == 1, "expected one unconfirmed Redis write")
                    orphan = extra.pop()
                finally:
                    lock.rollback()
            require(not current.allows(orphan, user) and 0 < store.ttl(orphan) <= 120,
                    "unconfirmed grant must have a TTL and no approval")
            read(guarded, b, 200)
            print("PASS ledger locked: read/logout/login=503, unissued key has TTL, B recovers=200")

            offline = root / "offline.db"
            database.rename(offline)
            try:
                read(guarded, b, 503)
                require(not database.exists(), "missing ledger was recreated")
            finally:
                offline.rename(database)
            read(guarded, b, 200)
            require(store.set(checked(b), "different-test-principal", xx=True, keepttl=True), "change owner")
            read(guarded, b, 401)
            require(store.set(checked(b), user, xx=True, keepttl=True), "restore owner")
            read(guarded, b, 200)
            # Contract the approval's deadline only, leaving the Redis TTL positive.
            with current.connection() as db:
                db.execute("UPDATE active SET expires_at=0 WHERE session_key=?", (checked(b),))
            require(store.pttl(checked(b)) > 0, "expected a live key at approval expiry")
            read(guarded, b, 401)
            require(current.purge_expired() == 1 and current.purge_expired() == 0, "expiry sweep")
            read(guarded, b, 401)
            print("PASS ledger checks: missing=503, restored=200, wrong user=401, expired=401, sweep=1/0")
    finally:
        stop(process)


class ObservedStore:
    """Record exception type and reply ordering, never keys, credentials or error text."""

    def __init__(self, store, reply_received):
        self.store = store
        self.reply_received = reply_received
        self.errors = []

    def __getattr__(self, name):
        operation = getattr(self.store, name)
        if name not in {"get", "set", "delete"}:
            return operation

        def call(*args, **kwargs):
            try:
                return operation(*args, **kwargs)
            except redis.RedisError as error:
                self.errors.append((type(error), self.reply_received.is_set()))
                raise
        return call


def verify_replies(redis_port, direct, credentials, *, hold_open):
    user = credentials["username"]
    mode = "timeout" if hold_open else "disconnect"
    expected = redis.exceptions.TimeoutError if hold_open else redis.exceptions.ConnectionError
    with ReplyDroppingRelay(redis_port) as relay:
        server = app.create_server(relay.port, user, credentials["password"], ttl=120)
        server.store = ObservedStore(server.store, relay.reply_received)
        port = server.server_port

        def interrupted(command, method, path, *, token=None, payload=None):
            before = relay.count(command)
            server.store.errors.clear()
            closed = relay.arm(command, hold_open=hold_open)
            start = time.monotonic()
            status, body = request(port, method, path, token, payload)
            elapsed = time.monotonic() - start
            error = "logout_unconfirmed" if path == "/logout" else "session_store_unavailable"
            require(status == 503 and body == {"error": error, "retry": True},
                    f"{mode} {command} returned the wrong HTTP result")
            require(server.store.errors == [(expected, True)],
                    f"{mode} {command} expected one {expected.__name__} after the relay received a reply")
            require(elapsed < 2, f"{mode} {command} exceeded HTTP budget")
            if hold_open:
                require(closed.wait(timeout=1), f"Redis client did not close after {command} timeout")
            require(relay.count(command) == before + 1, f"{command} was automatically retried")
            print(f"PASS {mode} {command}: {expected.__name__}, {path}=503, "
                  f"forwarded=1, elapsed={elapsed:.3f}s")
            return relay.dropped_reply

        thread = threading.Thread(target=server.serve_forever, name="session-fault-http")
        thread.start()
        try:
            baseline = set(direct.scan_iter("lab:session:*"))
            reply = interrupted("SET", "POST", "/login", payload=credentials)
            require(reply == b"+OK\r\n", "SET did not really succeed before reply loss")
            orphan = set(direct.scan_iter("lab:session:*")) - baseline
            require(len(orphan) == 1, "expected exactly one orphan session")
            key = orphan.pop()
            require(direct.get(key) == user and 0 < direct.ttl(key) <= 120, "orphan value or TTL differs")
            require(direct.expire(key, 1), "shorten orphan TTL")
            deadline = time.monotonic() + 4
            while direct.exists(key) and time.monotonic() < deadline:
                time.sleep(0.05)
            require(not direct.exists(key), "orphan did not actually expire")
            print(f"PASS {mode} SET recovery: no token; one orphan with TTL>0 -> shortened 1s expiry")

            status, body = request(port, "POST", "/login", payload=credentials)
            require(status == 200, "normal relay login failed")
            token = body["token"]
            key = app.session_key(token)
            require(direct.get(key) == user, "normal login missing from real Redis")
            require(request(port, "GET", "/me", token)[0] == 200, "relay session not valid")
            reply = interrupted("GET", "GET", "/me", token=token)
            require(reply == f"${len(user.encode())}\r\n{user}\r\n".encode() and direct.get(key) == user,
                    "withheld GET did not return the real user or changed Redis state")
            require(request(port, "GET", "/me", token) == (200, {"user": user}),
                    "same token did not recover after lost GET reply")
            print(f"PASS {mode} GET recovery: session retained; same token retry=200")

            before = relay.count("DEL")
            reply = interrupted("DEL", "POST", "/logout", token=token)
            require(reply == b":1\r\n", "DEL did not really remove one session")
            require(not direct.exists(key), "lost DEL reply left session present")
            if hold_open:
                reply = interrupted("GET", "GET", "/me", token=token)
                require(reply == b"$-1\r\n", "expected a real nil reply for revoked session")
            require(request(port, "GET", "/me", token)[0] == 401, "deleted session was still authorized")
            if hold_open:
                print("PASS timeout GET after revocation: withheld nil=503; confirmed miss=401")
            require(request(port, "POST", "/logout", token)[0] == 204, "DEL=0 retry failed")
            require(relay.last_reply("DEL") == b":0\r\n", "explicit retry did not return real DEL=0")
            require(relay.count("DEL") == before + 2, "explicit DEL retry count differs")
            require(request(port, "POST", "/logout", token)[0] == 204, "second DEL=0 retry failed")
            require(relay.last_reply("DEL") == b":0\r\n", "second retry did not return real DEL=0")
            require(relay.count("DEL") == before + 3, "repeated explicit DEL retry count differs")
            require(not relay.errors, "relay protocol or socket errors occurred")
            print(f"PASS {mode} DEL recovery: key absent; /me=401; explicit retries=204/204, DEL count=3")
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
            server.store.close()
            require(not thread.is_alive(), "fault HTTP thread still running")
    require(not relay.connections, "relay connections still tracked after cleanup")
    print(f"CLEANUP: {mode} HTTP thread, relay acceptor/workers and all relay connections stopped")


def verify_relay_cleanup(redis_port):
    probe = None
    try:
        with ReplyDroppingRelay(redis_port) as interrupted_relay:
            # Leave the worker waiting for client EOF during exceptional teardown.
            closed = interrupted_relay.arm("PING", hold_open=True)
            probe = socket.create_connection(("127.0.0.1", interrupted_relay.port), timeout=3)
            probe.sendall(b"*1\r\n$4\r\nPING\r\n")
            require(interrupted_relay.reply_received.wait(timeout=2)
                    and interrupted_relay.dropped_reply == b"+PONG\r\n" and not closed.is_set(),
                    "missing held Redis PONG before cleanup")
            with interrupted_relay.lock:
                require(len(interrupted_relay.connections) == 2, "failure probe has no active connection pair")
            raise RuntimeError("injected relay context failure")
    except RuntimeError as error:
        require(str(error) == "injected relay context failure", "unexpected relay failure")
        require(not interrupted_relay.connections and not interrupted_relay.acceptor.is_alive()
                and not any(worker.is_alive() for worker in interrupted_relay.workers),
                "failure path left relay resources running before probe close")
    finally:
        if probe is not None:
            probe.close()
    print("PASS relay failure cleanup: interrupted while holding PONG; acceptor/workers and connections closed")


if __name__ == "__main__":
    def interrupted(*_):
        raise SystemExit("verification interrupted; cleaning owned processes")
    for interrupt in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(interrupt, interrupted)
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-server", type=Path, required=True)
    run(parser.parse_args().redis_server.resolve())
