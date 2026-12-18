"""Small, fixed manifests: complete each committed import chunk only once."""
import json
import re

from nats.errors import TimeoutError as NatsTimeout
from nats.js.errors import KeyWrongLastSequenceError


def encode(state):
    return json.dumps(state, sort_keys=True, separators=(",", ":")).encode()


def initial(plan):
    if not plan or len(plan) > 128:
        raise ValueError("use a manifest with 1–128 chunks for this example")
    for chunk, (rows, digest) in plan.items():
        if (not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", chunk)
                or type(rows) is not int or not 1 <= rows <= 100000
                or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("invalid chunk manifest")
    return encode({"plan": plan, "done": [], "completed": 0})


async def record(kv, key, chunk, rows, digest, *, attempts=6):
    """Call with an immutable receipt from an already committed import."""
    if type(rows) is not int:
        raise ValueError("row count must be an integer")
    if not 1 <= attempts <= 10:
        raise ValueError("attempts must be 1–10")
    for _ in range(attempts):
        try:
            entry = await kv.get(key)
            state = json.loads(entry.value)
            if state["plan"].get(chunk) != [rows, digest]:
                return "RECEIPT_MISMATCH", state["completed"]
            if chunk in state["done"]:
                return "ALREADY_COUNTED", state["completed"]
            state["done"].append(chunk)
            state["done"].sort()
            state["completed"] += rows
            await kv.update(key, encode(state), last=entry.revision)
            return "COUNTED", state["completed"]
        except (KeyWrongLastSequenceError, NatsTimeout):
            # Retry the same immutable receipt, never a blind addition.
            continue
    return "UNKNOWN", None
