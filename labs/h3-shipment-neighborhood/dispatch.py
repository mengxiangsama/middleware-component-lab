"""One local depot. A committed request is also its immutable receipt."""
import json

from shipment_cells import Shipment, complete_radius

DEPOT = (31.2302, 121.47)
RADIUS_KM = 0.65
SCHEMA = """
CREATE TABLE receipt(request TEXT NOT NULL PRIMARY KEY, rider TEXT NOT NULL, lines TEXT NOT NULL);
CREATE TABLE disposition(request TEXT NOT NULL PRIMARY KEY REFERENCES receipt(request),
                         result TEXT NOT NULL CHECK(result IN ('released','picked_up')));
CREATE VIEW released AS SELECT request FROM disposition WHERE result='released';
CREATE TABLE pending(id TEXT NOT NULL PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL,
                     version INTEGER NOT NULL, claimed_by TEXT REFERENCES receipt(request));
"""


class Unavailable(Exception):
    pass


def candidates(db):
    rows = db.execute("SELECT id, lat, lon, version FROM pending WHERE claimed_by IS NULL").fetchall()
    versions = {key: version for key, _, _, version in rows}
    points = [Shipment(key, (lat, lon)) for key, lat, lon, _ in rows]
    return [(key, versions[key]) for key, _ in complete_radius(points, DEPOT, RADIUS_KM)]


def claim(db, request, rider, selected):
    """On an idle connection. Reuse the original request and lines after a lost reply."""
    lines = list(selected)
    if not lines or db.in_transaction:
        raise ValueError("need selected shipments and an idle connection")
    for key in [request, rider, *(item for item, _ in lines)]:
        if type(key) is not str or not key.strip():
            raise ValueError("missing identifier")
    if len({key for key, _ in lines}) != len(lines) or any(
            type(v) is not int or not 1 <= v < 2**63 for _, v in lines):
        raise ValueError("duplicate shipment or invalid version")
    payload = json.dumps(sorted(lines))
    db.execute("BEGIN IMMEDIATE")
    try:
        prior = db.execute("SELECT rider, lines FROM receipt WHERE request=?", (request,)).fetchone()
        if prior is not None:
            if tuple(prior) != (rider, payload):
                raise ValueError("request content differs")
            outcome = terminal_result(db, request) or "replay"
        else:
            db.execute("INSERT INTO receipt VALUES(?,?,?)", (request, rider, payload))
            for key, version in sorted(lines):
                point = db.execute("SELECT lat, lon FROM pending WHERE id=?", (key,)).fetchone()
                if not point or not complete_radius([Shipment(key, tuple(point))], DEPOT, RADIUS_KM):
                    raise Unavailable(key)
                changed = db.execute(
                    "UPDATE pending SET claimed_by=? WHERE id=? AND version=? AND claimed_by IS NULL",
                    (request, key, version))
                if changed.rowcount != 1:
                    raise Unavailable(key)
            outcome = "claimed"
        db.execute("COMMIT")
        return outcome
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def terminal_result(db, request):
    row = db.execute("SELECT result FROM disposition WHERE request=?", (request,)).fetchone()
    return row[0] if row else None


def release(db, request, rider):
    """Return a whole uncollected batch using its original claim ID and authenticated rider."""
    return _finish(db, request, rider, "released")


def pickup(db, request, rider):
    """Record collection once. A repeat observation is never another handover."""
    return _finish(db, request, rider, "picked_up")


def _finish(db, request, rider, action):
    if db.in_transaction or any(type(k) is not str or not k.strip() for k in (request, rider)):
        raise ValueError("need an idle connection and both identifiers")
    db.execute("BEGIN IMMEDIATE")
    try:
        prior = db.execute("SELECT rider, lines FROM receipt WHERE request=?", (request,)).fetchone()
        if prior is None or prior[0] != rider:
            raise Unavailable(request)
        result = terminal_result(db, request)
        if result is not None and result != action:
            raise Unavailable(request)
        if result is None:
            for key, version in json.loads(prior[1]):
                if action == "released":
                    changed = db.execute(
                        "UPDATE pending SET claimed_by=NULL, version=version+1 "
                        "WHERE id=? AND claimed_by=? AND version=? AND version < 9223372036854775807",
                        (key, request, version))
                    if changed.rowcount != 1:
                        raise Unavailable(key)
                elif not db.execute(
                        "SELECT 1 FROM pending WHERE id=? AND claimed_by=? AND version=?",
                        (key, request, version)).fetchone():
                    raise Unavailable(key)
            db.execute("INSERT INTO disposition VALUES(?,?)", (request, action))
        db.execute("COMMIT")
        if result == "picked_up":
            return "already_picked_up"
        return action
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
