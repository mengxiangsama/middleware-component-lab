"""One approved picking line, one etcd cluster. All business writes stay in etcd."""
from base64 import b64decode, b64encode
from contextlib import closing
from http.client import HTTPConnection
import json
import re

from release import Quotas, REQUIRED, validate_bundle


PREFIX = "/lab/picking/line-a/"
ACTIVE = PREFIX + "approval"


class Blocked(Exception):
    """Do not register a new plan until the files and approval agree."""


class Conflict(Exception):
    """Do not reuse a revision or attempt for a different payload."""


def encode(value):
    return b64encode(value.encode()).decode()


class Gateway:
    """Loopback-only etcd v3 JSON gateway for the lab."""

    def __init__(self, port):
        self.port = port

    def post(self, path, payload):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=3)) as conn:
            conn.request("POST", "/v3/" + path, json.dumps(payload),
                         {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                if response.status != 200:
                    raise OSError(f"etcd HTTP {response.status}")
                result = json.load(response)
                if "error" in result:
                    raise OSError("etcd rejected request")
                return result

    def read(self, key):
        rows = self.post("kv/range", {"key": encode(key)}).get("kvs", [])
        if not rows:
            return 0, None
        row, = rows
        return int(row["mod_revision"]), json.loads(b64decode(row["value"]))

    def put_if(self, key, value, conditions):
        return self.put_many_if({key: value}, conditions)

    def put_many_if(self, values, conditions):
        """Apply all distinct keys at one revision, or leave them all untouched."""
        return bool(self.mutate_if(values, conditions))

    def mutate_if(self, values, conditions, *, delete=(), equal_values=()):
        """Return the transaction revision, or zero if any comparison failed."""
        if set(values).intersection(delete) or len(set(delete)) != len(delete):
            raise ValueError("each key may only be modified once")
        comparisons = []
        for name, revision in conditions:
            # Zero denotes absence. Nonzero is the observed key modification revision.
            target, field = ("MOD", "mod_revision") if revision else ("VERSION", "version")
            comparisons.append({"key": encode(name), "result": "EQUAL",
                                "target": target, field: str(revision)})
        for name, expected in equal_values:
            # Compare the same encoded bytes that this gateway writes.
            comparisons.append({"key": encode(name), "result": "EQUAL", "target": "VALUE",
                                "value": encode(json.dumps(expected, sort_keys=True))})
        writes = [{"request_put": {"key": encode(key),
                                   "value": encode(json.dumps(value, sort_keys=True))}}
                  for key, value in values.items()]
        # No range_end: delete exactly the named keys, never a prefix.
        writes.extend({"request_delete_range": {"key": encode(key)}} for key in delete)
        result = self.post("kv/txn", {"compare": comparisons, "success": writes})
        return int(result["header"]["revision"]) if result.get("succeeded") else 0


def approval_identity(plan):
    return {"revision": plan.revision, "sha256": dict(plan.digests)}


def approve(db, revision, files, *, expected, expected_mod=None):
    """Trusted publisher only. Use the approved artifact, never a worker's restored files."""
    candidate = approval_identity(validate_bundle(revision, dict(files)))
    mod, active = db.read(ACTIVE)
    if candidate == active:
        return "REPLAY"
    if expected_mod is not None and mod != expected_mod:
        raise Conflict("approval changed since editing began")
    previous = active["revision"] if active is not None else 0
    if type(expected) is not int or previous != expected or revision <= previous:
        raise Conflict("stale edit or conflicting approval")
    if not db.put_if(ACTIVE, candidate, [(ACTIVE, mod)]):
        raise Conflict("approval changed during publication")
    return "APPROVED"


def plan_key(attempt):
    if not isinstance(attempt, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", attempt):
        raise ValueError("invalid picking attempt")
    return PREFIX + "plans/" + attempt


def _replay(record, demand):
    if record["demand"] != demand:
        raise Conflict("same attempt with different outstanding units")
    return record, True


def checked_demand(outstanding):
    demand = dict(outstanding)
    if set(demand) != set(REQUIRED) or any(type(n) is not int or n < 0 for n in demand.values()):
        raise ValueError("expected both warehouses with non-negative integer demand")
    return demand


def prepare_plan(root, attempt, demand, mod, active, directory):
    if not mod:
        raise Blocked("approval missing")
    source = root if directory is None else directory(root, active)
    plan = Quotas(source).reload()
    if active != approval_identity(plan):
        raise Blocked("approval missing or files do not match it")
    return {"attempt": attempt, "demand": demand, "revision": plan.revision,
            "approval_mod": mod, "picked": {w: plan.pick(w, demand[w]) for w in REQUIRED}}


def register(db, root, attempt, outstanding, *, directory=None):
    """Return (durable plan, replayed). A replay is a receipt, never another dispatch."""
    key = plan_key(attempt)
    demand = checked_demand(outstanding)
    _, recorded = db.read(key)
    if recorded is not None:
        return _replay(recorded, demand)

    mod, active = db.read(ACTIVE)
    result = prepare_plan(root, attempt, demand, mod, active, directory)
    if db.put_if(key, result, [(ACTIVE, mod), (key, 0)]):
        return result, False

    # The approval changed, another worker won the attempt, or both happened.
    _, recorded = db.read(key)
    if recorded is None:
        raise Blocked("approval changed before registration")
    return _replay(recorded, demand)
