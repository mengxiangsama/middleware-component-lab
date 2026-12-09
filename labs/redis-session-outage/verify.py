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
            verify_lost_replies(redis_port, store, user, password, credentials)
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


def verify_lost_replies(redis_port, direct, user, password, credentials):
    with ReplyDroppingRelay(redis_port) as relay:
        server = app.create_server(relay.port, user, password, ttl=120)
        thread = threading.Thread(target=server.serve_forever, name="session-fault-http")
        thread.start()
        try:
            port = server.server_port
            baseline = set(direct.scan_iter("lab:session:*"))
            before = relay.count("SET")
            relay.arm("SET")
            status, body = request(port, "POST", "/login", payload=credentials)
            require(status == 503 and "token" not in body, "lost SET reply issued a token")
            require(relay.dropped_reply == b"+OK\r\n", "SET did not really succeed before reply loss")
            require(relay.count("SET") == before + 1, "SET was automatically retried")
            orphan = set(direct.scan_iter("lab:session:*")) - baseline
            require(len(orphan) == 1, "expected exactly one orphan session")
            key = orphan.pop()
            require(direct.get(key) == user and 0 < direct.ttl(key) <= 120, "orphan value or TTL differs")
            require(direct.expire(key, 1), "shorten orphan TTL")
            deadline = time.monotonic() + 4
            while direct.exists(key) and time.monotonic() < deadline:
                time.sleep(0.05)
            require(not direct.exists(key), "orphan did not actually expire")
            print("PASS lost SET reply: real +OK dropped; /login=503 without token; SET count=1; one orphan with TTL>0 -> shortened 1s expiry")

            status, body = request(port, "POST", "/login", payload=credentials)
            require(status == 200, "normal relay login failed")
            token = body["token"]
            key = app.session_key(token)
            require(direct.get(key) == user, "normal login missing from real Redis")
            require(request(port, "GET", "/me", token)[0] == 200, "relay session not valid")
            before = relay.count("GET")
            relay.arm("GET")
            require(request(port, "GET", "/me", token)[0] == 503, "lost GET reply was accepted")
            require(relay.dropped_reply.startswith(b"$") and direct.get(key) == user,
                    "GET reply loss changed Redis state")
            require(relay.count("GET") == before + 1, "GET was automatically retried")
            require(request(port, "GET", "/me", token)[0] == 200, "same token did not recover after lost GET reply")
            print("PASS lost GET reply: /me=503; GET count delta=1; direct session retained; same token retry=200")

            before = relay.count("DEL")
            relay.arm("DEL")
            status, body = request(port, "POST", "/logout", token)
            require(status == 503 and body["error"] == "logout_unconfirmed", "lost DEL reply claimed logout success")
            require(relay.dropped_reply == b":1\r\n", "DEL did not really remove one session")
            require(not direct.exists(key), "lost DEL reply left session present")
            require(relay.count("DEL") == before + 1, "DEL was automatically retried")
            require(request(port, "GET", "/me", token)[0] == 401, "deleted session was still authorized")
            require(request(port, "POST", "/logout", token)[0] == 204, "DEL=0 retry failed")
            require(relay.last_reply("DEL") == b":0\r\n", "explicit retry did not return real DEL=0")
            require(relay.count("DEL") == before + 2, "explicit DEL retry count differs")
            require(request(port, "POST", "/logout", token)[0] == 204, "second DEL=0 retry failed")
            require(relay.last_reply("DEL") == b":0\r\n", "second retry did not return real DEL=0")
            require(relay.count("DEL") == before + 3, "repeated explicit DEL retry count differs")
            require(not relay.errors, "relay protocol or socket errors occurred")
            print("PASS lost DEL reply: real :1 dropped; /logout=503; direct key absent; DEL count=1; /me=401; explicit retries=204/204, DEL count=3")
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
            server.store.close()
            require(not thread.is_alive(), "fault HTTP thread still running")
    require(not relay.connections, "relay connections still tracked after cleanup")
    print("CLEANUP: response-loss HTTP thread, relay acceptor/workers and all relay connections stopped")
    probe = None
    try:
        with ReplyDroppingRelay(redis_port) as interrupted_relay:
            probe = app.client(interrupted_relay.port)
            require(probe.ping(), "failure-cleanup relay did not connect to real Redis")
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
    print("PASS relay failure cleanup: injected context exception; acceptor/workers and connections closed")


if __name__ == "__main__":
    def interrupted(*_):
        raise SystemExit("verification interrupted; cleaning owned processes")
    for interrupt in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(interrupt, interrupted)
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-server", type=Path, required=True)
    run(parser.parse_args().redis_server.resolve())
