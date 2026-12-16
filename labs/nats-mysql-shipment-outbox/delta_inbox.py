"""One InnoDB transaction per delivery or operator decision, serialized by shipment."""
import json

from outbox import transaction
from run_lab import read


class InjectedFailure(Exception):
    pass


def positive(*values):
    if any(type(x) is not int or not 0 < x < 2**63 for x in values):
        raise ValueError("expected positive signed BIGINT values")


def lock_tally(db, id_):
    rows = read(db, "SELECT last_applied,total_units FROM tally WHERE id=%s FOR UPDATE", (id_,))
    if not rows:
        raise ValueError("shipment was not initialized")
    return rows[0]


def decision(db, id_, seq):
    rows = read(db, "SELECT candidates,chosen FROM delta_review WHERE id=%s AND seq=%s FOR UPDATE",
                (id_, seq))
    if rows:
        candidates, chosen = rows[0]
        return tuple(json.loads(candidates)), chosen


def advance(db, id_, last, total):
    """Called with tally locked. A disputed receipt is a barrier, just like a gap."""
    applied = []
    while True:
        key = (id_, last + 1)
        rows = read(db, "SELECT units FROM received WHERE id=%s AND seq=%s FOR UPDATE", key)
        if not rows:
            break
        units = rows[0][0]
        if read(db, "SELECT 1 FROM delta_conflict WHERE id=%s AND seq=%s LIMIT 1 FOR UPDATE", key):
            reviewed = decision(db, *key)
            if not reviewed:
                break
            units = reviewed[1]
        last += 1
        total += units
        applied.append(last)
    if applied:
        read(db, "UPDATE tally SET last_applied=%s,total_units=%s WHERE id=%s", (last, total, id_))
    return tuple(applied)


def accept(db, raw, fault=False):
    item = json.loads(raw)
    id_, seq, units = (item[k] for k in ("shipment_id", "seq", "units"))
    positive(id_, seq, units)

    def write():
        last, total = lock_tally(db, id_)
        old = read(db, "SELECT units FROM received WHERE id=%s AND seq=%s FOR UPDATE", (id_, seq))
        if old:
            reviewed = decision(db, id_, seq)
            if reviewed and units in reviewed[0]:
                return ("REPLAY" if units == reviewed[1] else "DISMISSED"), ()
            if old == ((units,),):
                return "REPLAY", ()
            read(db, "INSERT INTO delta_conflict VALUES (%s,%s,%s) "
                     "ON DUPLICATE KEY UPDATE units=delta_conflict.units", (id_, seq, units))
            return "CONFLICT", ()
        if seq <= last:
            raise RuntimeError("missing historical receipt; cannot apply")
        read(db, "INSERT INTO received VALUES (%s,%s,%s)", (id_, seq, units))
        applied = advance(db, id_, last, total)
        if fault:
            raise InjectedFailure("before committing receipts and tally")
        return ("APPLIED" if applied else "BUFFERED"), applied

    return transaction(db, write)


def resolve(db, id_, seq, expected, chosen, *, fault=False):
    """Review only the next unapplied receipt. Preserve the original and all alternatives."""
    expected = tuple(sorted(expected))
    positive(id_, seq, chosen, *expected)
    if len(set(expected)) != len(expected) or len(expected) < 2 or chosen not in expected:
        raise ValueError("select one of the distinct quantities reviewed")

    def write():
        last, total = lock_tally(db, id_)
        prior = decision(db, id_, seq)
        if prior:
            return ("REPLAY" if prior == (expected, chosen) else "DECIDED"), ()
        if seq <= last:
            return "ALREADY_APPLIED", ()
        if seq != last + 1:
            return "NOT_NEXT", ()
        key = (id_, seq)
        first = read(db, "SELECT units FROM received WHERE id=%s AND seq=%s FOR UPDATE", key)
        others = read(db, "SELECT units FROM delta_conflict WHERE id=%s AND seq=%s FOR UPDATE", key)
        if not first or not others or tuple(sorted(row[0] for row in first + others)) != expected:
            return "STALE", ()
        read(db, "INSERT INTO delta_review(id,seq,candidates,chosen) VALUES (%s,%s,%s,%s)",
             (id_, seq, json.dumps(expected), chosen))
        applied = advance(db, id_, last, total)
        if not applied or applied[0] != seq:
            raise RuntimeError("decision did not advance the reviewed receipt")
        if fault:
            raise InjectedFailure("before committing review and tally")
        return "RESOLVED", applied

    return transaction(db, write)
