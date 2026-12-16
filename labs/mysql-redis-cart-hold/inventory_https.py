"""Loopback lab. Only the inventory service has the inventory connection settings."""
from http.client import HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler
import json
import re
import ssl

import pymysql

from bridge import Fence, decide_checked
from bridge_http import decode_verdict


ORDER_SERVICE = "urn:cart-lab:orders"


def inventory_handler(read_prepared):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            # TLS authenticates the certificate. This route additionally authorizes the order service.
            names = self.connection.getpeercert().get("subjectAltName", ())
            if ("URI", ORDER_SERVICE) not in names:
                self.send_error(403)
                return
            match = re.fullmatch(r"/prepared/([1-9][0-9]{0,9})", self.path)
            if not match:
                self.send_error(404)
                return
            try:
                row = read_prepared(int(match[1]))
            except pymysql.MySQLError:
                self.send_error(503)
                return
            if row is None:
                self.send_error(404)
                return
            data = json.dumps(dict(hold_id=row.hold_id, operation=row.operation.hex(),
                                   member=row.member, qty=row.qty, state="FENCED")).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


class ServiceAccessError(Exception):
    """Stop automatic retries until the caller's access or TLS setup has been checked."""


def fetch_prepared(port, tls, hold_id):
    client = HTTPSConnection("127.0.0.1", port, context=tls, timeout=3)
    try:
        client.request("GET", f"/prepared/{hold_id}")
        response = client.getresponse()
        if response.status == 403:
            raise ServiceAccessError("inventory returned 403")
        if response.status != 200 or response.length is None or not 0 < response.length <= 1024:
            return None
        body = decode_verdict(response.read())
        if (not isinstance(body, dict) or body.get("state") != "FENCED"
                or any(type(body.get(k)) is not int for k in ("hold_id", "member", "qty"))
                or not isinstance(body.get("operation"), str)
                or not re.fullmatch(r"(?:[0-9a-f]{2}){1,64}", body["operation"])):
            return None
        return Fence(body["hold_id"], bytes.fromhex(body["operation"]), body["member"], body["qty"])
    except ssl.SSLError as exc:
        raise ServiceAccessError("inventory TLS failed") from exc
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        client.close()


def decide_via_service(orders, f, wanted, port, tls):
    """Internal order operation. The caller has already authorized the business action."""
    try:
        return decide_checked(orders, f, wanted, lambda hold_id: fetch_prepared(port, tls, hold_id))
    except ServiceAccessError:
        return "ACCESS_ERROR"
