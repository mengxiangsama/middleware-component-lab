"""Only a trusted order service may answer a prepared operation lookup."""
from http.client import HTTPConnection, HTTPException
import json

from bridge import apply_verdict


def query(port, method, f, wanted=None):
    client = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        request = json.dumps(dict(hold_id=f.hold_id, member=f.member, qty=f.qty, decision=wanted))
        client.request(method, "/verdict/" + f.operation.hex(),
                       body=request if method == "POST" else None,
                       headers={"Content-Type": "application/json"})
        response = client.getresponse()
        # Not-found, service unavailable and any non-canonical response are uncertain.
        if response.status != 200:
            return None
        if response.length is None or not 0 < response.length <= 1024:
            return None
        body = json.loads(response.read())
        if (not isinstance(body, dict) or body.get("operation") != f.operation.hex()
            or any(type(body.get(key)) is not int for key in ("hold_id", "member", "qty"))
            or body.get("decision") not in ("PENDING", "COMMIT", "ABORT")):
            return None
        return body["hold_id"], body["member"], body["qty"], body["decision"]
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        client.close()


def reconcile(inventory, port, fence):
    # Network failure never chooses ABORT. Even a usable result must match the
    # prepared tuple and pass the inventory row's own transactional check.
    return apply_verdict(inventory, fence, query(port, "GET", fence))
