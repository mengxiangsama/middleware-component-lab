"""Persist an immutable copy of a known order outcome on a standalone Redis primary."""
import re

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

WRITE = """
local prior = redis.call('GET', KEYS[1])
if prior and prior ~= ARGV[1] then return 'conflict' end
if not prior and ARGV[2] == 'retry' then return 'missing' end
-- A fresh connection needs its own write offset. Never change an existing deadline.
redis.call('SET', KEYS[1], ARGV[1], 'KEEPTTL')
if prior then return 'replayed' end
return 'created'
"""


def confirm(port, order, outcome, *, retry, timeout_ms=2800):
    """The caller owns the canonical outcome. Never invoke order processing here."""
    if not isinstance(order, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", order):
        raise ValueError("invalid order")
    if not isinstance(outcome, bytes) or not outcome or type(retry) is not bool:
        raise ValueError("expected canonical bytes and explicit retry flag")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 10000:
        raise ValueError("bounded timeout required")
    with Redis(host="127.0.0.1", port=port, socket_connect_timeout=2,
               socket_timeout=timeout_ms / 1000 + 2, retry=Retry(NoBackoff(), 0)) as db:
        # One connection per attempt. No MULTI, no automatic pipeline replay.
        with db.pipeline(transaction=False) as pipe:
            pipe.eval(WRITE, 1, "lab:order:" + order, outcome, "retry" if retry else "create")
            pipe.waitaof(1, 1, timeout_ms)
            action, counts = pipe.execute()
    if action in (b"conflict", b"missing"):
        return action.decode(), None  # No write: counts cannot attest to this receipt.
    local, replicas = counts
    return action.decode(), (local, replicas)


def decision(reply):
    """Only a write confirmed on this connection can meet the requested threshold."""
    action, counts = reply
    if action in ("missing", "conflict"):
        return "review"
    if action not in ("created", "replayed"):
        raise ValueError("unexpected action")
    local, replicas = counts
    return "confirmed" if local == 1 and replicas >= 1 else "unconfirmed"
