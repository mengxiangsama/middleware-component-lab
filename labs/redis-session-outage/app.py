"""Loopback-only opaque bearer sessions; Redis failure is not session absence."""
import argparse
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry


def client(port):
    return redis.Redis(host="127.0.0.1", port=port, decode_responses=True,
                       socket_connect_timeout=0.3, socket_timeout=0.3,
                       retry=Retry(NoBackoff(), 0), retry_on_timeout=False)


def session_key(token):
    return "lab:session:" + hashlib.sha256(token.encode()).hexdigest()


def create_server(redis_port, username, password, ttl=120, http_port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Never log passwords or bearer tokens.

        def reply(self, status, value=None):
            body = json.dumps(value).encode() if value is not None else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            if status == 401:
                self.send_header("WWW-Authenticate", "Bearer")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def token(self):
            match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", self.headers.get("Authorization", ""))
            return match[1] if match else None

        def do_GET(self):
            if self.path != "/me":
                return self.reply(404, {"error": "not_found"})
            token = self.token()
            if token is None:
                return self.reply(401, {"error": "login_required"})
            try:
                value = self.server.store.get(session_key(token))
            except redis.RedisError:
                return self.reply(503, {"error": "session_store_unavailable", "retry": True})
            if value is None:
                return self.reply(401, {"error": "login_required"})
            return self.reply(200, {"user": value})

        def do_POST(self):
            if self.path == "/logout":
                token = self.token()
                if token is None:
                    return self.reply(401, {"error": "login_required"})
                try:
                    self.server.store.delete(session_key(token))
                except redis.RedisError:
                    return self.reply(503, {"error": "logout_unconfirmed", "retry": True})
                return self.reply(204)
            if self.path != "/login":
                return self.reply(404, {"error": "not_found"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError("invalid size")
                payload = json.loads(self.rfile.read(size))
                user, supplied = payload["username"], payload["password"]
                if not isinstance(user, str) or not isinstance(supplied, str):
                    raise ValueError("invalid credential types")
            except (ValueError, KeyError, TypeError):
                return self.reply(400, {"error": "invalid_request"})
            if not (hmac.compare_digest(user.encode("utf-8", "surrogatepass"), username.encode())
                    and hmac.compare_digest(supplied.encode("utf-8", "surrogatepass"), password.encode())):
                return self.reply(401, {"error": "invalid_credentials"})
            token = secrets.token_urlsafe(32)
            try:
                saved = self.server.store.set(session_key(token), username, ex=ttl, nx=True)
            except redis.RedisError:
                return self.reply(503, {"error": "session_store_unavailable", "retry": True})
            if not saved:
                return self.reply(503, {"error": "session_not_created", "retry": True})
            return self.reply(200, {"token": token, "expires_in": ttl})

    if ttl <= 0:
        raise ValueError("ttl must be positive")
    server = ThreadingHTTPServer(("127.0.0.1", http_port), Handler)
    server.store = client(redis_port)
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-port", type=int, required=True)
    parser.add_argument("--http-port", type=int, default=18080)
    parser.add_argument("--ttl", type=int, default=120)
    args = parser.parse_args()
    server = create_server(args.redis_port, os.environ["LAB_USERNAME"],
                           os.environ["LAB_PASSWORD"], args.ttl, args.http_port)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        server.store.close()
