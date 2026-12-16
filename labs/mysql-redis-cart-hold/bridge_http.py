"""Only a trusted order service may answer a prepared operation lookup."""
from http.client import HTTPConnection, HTTPException
import json

from bridge import apply_verdict


def decode_verdict(payload):
    # Inspect decoded names before a dict can silently overwrite the first decision.
    def unique_fields(pairs):
        fields = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("duplicate verdict field")
            fields[key] = value
        return fields

    return json.loads(payload, object_pairs_hook=unique_fields)


def read_reply(response, f):
    # Not-found, service unavailable and any non-canonical response are uncertain.
    if response.status != 200:
        return None
    if response.length is None or not 0 < response.length <= 1024:
        return None
    body = decode_verdict(response.read())
    if (not isinstance(body, dict) or body.get("operation") != f.operation.hex()
        or any(type(body.get(key)) is not int for key in ("hold_id", "member", "qty"))
        or body.get("decision") not in ("PENDING", "COMMIT", "ABORT")):
        return None
    return body["hold_id"], body["member"], body["qty"], body["decision"]


def query(port, method, f, wanted=None):
    client = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        request = json.dumps(dict(hold_id=f.hold_id, member=f.member, qty=f.qty, decision=wanted))
        client.request(method, "/verdict/" + f.operation.hex(),
                       body=request if method == "POST" else None,
                       headers={"Content-Type": "application/json"})
        response = client.getresponse()
        return read_reply(response, f)
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        client.close()


def reconcile(inventory, port, fence):
    # Network failure never chooses ABORT. Even a usable result must match the
    # prepared tuple and pass the inventory row's own transactional check.
    return apply_verdict(inventory, fence, query(port, "GET", fence))
