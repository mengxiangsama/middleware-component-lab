"""A successful release has its own durable receipt, independent of later approvals."""
import re

from admission import ACTIVE, PREFIX, Blocked, Conflict, approval_identity
from publishers import stage
from release import validate_bundle


class Retired(Exception):
    """The ID stays reserved but the original edit can no longer be verified."""


def receipt_key(request):
    if not isinstance(request, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request):
        raise ValueError("invalid publication request")
    return PREFIX + "publications/" + request


def lookup(db, request):
    """Return the full receipt or (0, None). A retired ID is neither of these."""
    mod, record = db.read(receipt_key(request))
    if record is not None and "retired" in record:
        raise Retired("publication details retired; do not reuse the ID")
    return mod, record


def publish(db, root, request, revision, files, *, expected, expected_mod):
    """Return (original etcd revision, replayed). Only for an already initialized line."""
    key = receipt_key(request)
    if any(type(n) is not int or n <= 0 for n in (expected, expected_mod)):
        raise ValueError("an existing approval and its edit base are required")
    frozen = dict(files)
    snapshot = validate_bundle(revision, frozen)
    target = approval_identity(snapshot)
    record = {"request": request, "expected": expected, "expected_mod": expected_mod,
              "approved": target}

    # Read the receipt AFTER the current approval. If another submission advanced
    # the approval first, its receipt is already visible. A later race hits the CAS.
    mod, current = db.read(ACTIVE)
    saved_mod, saved = lookup(db, request)
    if saved_mod:
        if saved != record:
            raise Conflict("publication request was used for a different edit")
        return saved_mod, True
    if current is None:
        raise Blocked("approval missing; do not reinitialize the line")
    if mod != expected_mod or current["revision"] != expected or revision <= expected:
        raise Conflict("stale base or non-increasing revision")

    stage(root, snapshot, frozen)
    applied = db.put_many_if({ACTIVE: target, key: record}, [(ACTIVE, mod), (key, 0)])
    # Success and a competing submission of this request both have durable evidence.
    saved_mod, saved = lookup(db, request)
    if saved_mod and saved == record:
        return saved_mod, not applied
    if applied:
        raise Blocked("successful write cannot be reconciled with the stored receipt")
    raise Conflict("approval or request changed during publication")
