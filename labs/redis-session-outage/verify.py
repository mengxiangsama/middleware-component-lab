"""Real HTTP + isolated Redis processes. No mocks, Docker or external accounts."""
import argparse
from http.client import HTTPConnection
import json
from pathlib import Path
import platform
import secrets
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import threading
import time

import redis
import app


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
        finally:
            if server:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()
                server.store.close()
            stop(process)
            store.close()
        require(process is None or process.poll() is not None, "test Redis still running")
    print("CLEANUP: test HTTP thread and Redis processes stopped; both temporary data directories removed")


if __name__ == "__main__":
    def interrupted(*_):
        raise SystemExit("verification interrupted; cleaning owned processes")
    for interrupt in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(interrupt, interrupted)
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-server", type=Path, required=True)
    run(parser.parse_args().redis_server.resolve())
