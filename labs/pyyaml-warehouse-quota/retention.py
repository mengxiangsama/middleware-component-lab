"""Retire the details of a closed publication without reopening its request ID."""
from admission import ACTIVE, PREFIX, Blocked, Conflict
from receipts import lookup, receipt_key


def permit_key(request):
    receipt_key(request)  # Same ID constraints as the publication.
    return PREFIX + "retirement-permits/" + request


def _revision(value):
    if type(value) is not int or value <= 0:
        raise ValueError("a positive observed etcd revision is required")


def _superseded(db, request, receipt_mod, receipt):
    observed, record = receipt
    if observed != receipt_mod or not record or record.get("request") != request:
        raise Conflict("receipt missing or changed")
    active_mod, active = db.read(ACTIVE)
    if not active or active_mod <= observed or active["revision"] <= record["approved"]["revision"]:
        raise Blocked("no newer approval")
    return active_mod


def authorize(db, request, receipt_mod, *, revoked_mod=0):
    """Trusted operator only, after the audit and retry periods have closed."""
    _revision(receipt_mod)
    active_mod = _superseded(db, request, receipt_mod, lookup(db, request))
    key = permit_key(request)
    if type(revoked_mod) is not int or revoked_mod < 0:
        raise ValueError("expected zero or the observed revocation revision")
    if revoked_mod:
        mod, previous = db.read(key)
        if mod != revoked_mod or not previous or "revoked" not in previous:
            raise Conflict("not the observed revocation")
    issued = db.mutate_if({key: {"request": request, "receipt_mod": receipt_mod}},
                          [(ACTIVE, active_mod), (receipt_key(request), receipt_mod), (key, revoked_mod)])
    if not issued:
        raise Conflict("approval, receipt or permit changed")
    return issued


def revoke(db, request, permit_mod):
    """A delayed cancellation must not cancel a subsequent authorization."""
    _revision(permit_mod)
    key = permit_key(request)
    mod, permit = db.read(key)
    if mod != permit_mod or not permit or permit.get("request") != request:
        raise Conflict("permit no longer current")
    # Keep the revocation until an explicit reissue. A late initial grant expects absence.
    revoked = db.mutate_if({key: {"revoked": permit_mod}}, [(key, permit_mod)])
    if not revoked:
        raise Conflict("permit changed before revocation")
    return revoked


def retire(db, request, receipt_mod, permit_mod):
    """The work item pins both revisions. Never refresh a stale permit automatically."""
    _revision(receipt_mod)
    _revision(permit_mod)
    key, permit = receipt_key(request), permit_key(request)
    marker = {"retired": receipt_mod, "permit_mod": permit_mod}
    # Read the permit first. If a concurrent retirement consumed it, the marker
    # must already be visible to the subsequent linearizable read.
    permission = db.read(permit)
    receipt = db.read(key)
    if receipt[1] == marker:
        return "REPLAY"
    active_mod = _superseded(db, request, receipt_mod, receipt)
    if permission != (permit_mod, {"request": request, "receipt_mod": receipt_mod}):
        raise Conflict("missing, revoked or superseded permit")
    changed = db.mutate_if({key: marker},
                           [(ACTIVE, active_mod), (key, receipt_mod), (permit, permit_mod)],
                           delete=(permit,))
    if changed:
        return "RETIRED"
    if db.read(key)[1] == marker:
        return "REPLAY"
    raise Conflict("approval, receipt or permit changed before retirement")
