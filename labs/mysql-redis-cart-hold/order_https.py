"""Read the order decision by operation, then settle one bounded page of inventory holds."""
from http.client import HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler
import json
import re
import ssl

import pymysql

from bridge import Fence, apply_verdict
from bridge_http import read_reply
from inventory_https import ServiceAccessError
from verify import execute


def verdict_handler(read_decision):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            names = self.connection.getpeercert().get("subjectAltName", ())
            if ("URI", "urn:cart-lab:inventory") not in names:
                self.send_error(403)
                return
            match = re.fullmatch(r"/verdict/((?:[0-9a-f]{2}){1,64})", self.path)
            if not match:
                self.send_error(404)
                return
            try:
                row = read_decision(bytes.fromhex(match[1]))
            except pymysql.MySQLError:
                self.send_error(503)
                return
            if row is None:
                self.send_error(404)
                return
            hold_id, member, qty, decision = row
            data = json.dumps(dict(operation=match[1], hold_id=hold_id, member=member,
                                   qty=qty, decision=decision)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def fetch_decision(port, tls, fence):
    client = HTTPSConnection("127.0.0.1", port, context=tls, timeout=3)
    try:
        client.request("GET", "/verdict/" + fence.operation.hex())
        response = client.getresponse()
        if response.status == 403:
            raise ServiceAccessError("order service returned 403")
        return read_reply(response, fence)
    except ssl.SSLError as exc:
        raise ServiceAccessError("order service TLS failed") from exc
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        client.close()


def recover_page(inventory, port, tls, *, after=0, limit=20):
    """Dedicated autocommit connection. Advance by last scanned ID, restart at zero next pass."""
    if type(after) is not int or after < 0:
        raise ValueError("use zero or the last scanned hold ID")
    if not inventory.get_autocommit() or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("need autocommit and a page size in 1..100")
    rows = execute(inventory, """
        SELECT hold_id, op, member, qty FROM reserved
        WHERE state='FENCED' AND hold_id > %s ORDER BY hold_id LIMIT %s
    """, (after, limit))
    outcomes = []
    for row in rows:
        fence = Fence(*row)
        # No row lock across the network. apply_verdict checks the current row under lock.
        decision = fetch_decision(port, tls, fence)
        outcomes.append((fence.hold_id, apply_verdict(inventory, fence, decision)))
    return outcomes
