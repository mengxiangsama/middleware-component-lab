"""Stock-side acceptance before XADD. Only the durable request determines the debit."""
from contextlib import closing, contextmanager
import sqlite3

from reservation import ACK, decide, initialize, parse, ticket


STREAM = "lab:stock:intent-wakeups"
GROUP = "stock-decisions"


def initialize_inbox(path):
    """New stock database only. Do not run the payload-based consumer on this stream."""
    initialize(path)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE intent (
                seq INTEGER PRIMARY KEY,
                event_id TEXT NOT NULL UNIQUE,
                sku TEXT NOT NULL REFERENCES stock(sku),
                units INTEGER NOT NULL CHECK (units BETWEEN 1 AND 999999999)
            );
            CREATE TRIGGER check_intent BEFORE INSERT ON receipt
            WHEN NOT EXISTS (
                SELECT 1 FROM intent WHERE event_id=NEW.event_id
                  AND sku=NEW.sku AND units=NEW.units
            )
            BEGIN
                SELECT RAISE(ABORT, 'receipt must match accepted request');
            END;
        """)


@contextmanager
def write(path):
    with closing(sqlite3.connect(path, timeout=.5, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db


def accept(path, event_id, sku, units):
    """Called by the authorized intake, not by the stream consumer. No stock promise yet."""
    if type(units) is not int:
        raise ValueError("integer quantity required")
    values = parse(("event_id", event_id, "sku", sku, "units", str(units)))
    with write(path) as db:
        saved = db.execute("SELECT sku,units FROM intent WHERE event_id=?", (event_id,)).fetchone()
        if saved:
            if saved != values[1:]:
                raise ValueError("changed request")
            return "replay"
        if not db.execute("SELECT 1 FROM stock WHERE sku=?", (sku,)).fetchone():
            raise LookupError("unknown SKU")
        db.execute("INSERT INTO intent(event_id,sku,units) VALUES (?,?,?)", values)
        return "accepted"


def wake(cmd, event_id):
    """Best effort only, after accept() commits. Resends can have different stream IDs."""
    return cmd("XADD", STREAM, "*", "event_id", event_id)


# A mismatched receipt makes both the requested and recorded balances suspect.
# A receipt without an intake record also blocks its recorded SKU.
HELD = """
WITH mismatch AS (
    SELECT i.sku AS requested, r.sku AS recorded
    FROM receipt r LEFT JOIN intent i ON i.event_id=r.event_id
    WHERE i.event_id IS NULL OR r.sku<>i.sku OR r.units<>i.units
), held(sku) AS (
    SELECT requested FROM mismatch WHERE requested IS NOT NULL
    UNION SELECT recorded FROM mismatch
)
"""


def held_skus(path):
    """Report suspect balances even when no missing receipt can be processed."""
    with closing(sqlite3.connect(path)) as db:
        return [row[0] for row in db.execute(HELD + "SELECT sku FROM held ORDER BY sku")]


def resolve(path, event_id):
    # A scan may have selected the ID before another worker committed its receipt.
    with write(path) as db:
        saved = db.execute("SELECT sku,units FROM intent WHERE event_id=?", (event_id,)).fetchone()
        if saved is None:
            raise LookupError("unknown request")
        # A mismatch may have appeared after the scan, or this may be a live delivery.
        if db.execute(HELD + "SELECT 1 FROM held WHERE sku=?", (saved[0],)).fetchone():
            raise RuntimeError("inconsistent receipt: reconcile affected SKU before retry")
        result = decide(db, event_id, *saved)
        if result == "CONFLICT":
            raise RuntimeError("inconsistent receipt: reconcile before retry")
        return result


def consume(cmd, path, owner, entry):
    item = ticket(cmd, owner, entry, stream=STREAM, group=GROUP)
    if len(item.fields) != 2 or item.fields[0] != "event_id":
        raise ValueError("expected a single event_id")
    result = resolve(path, item.fields[1])
    acked = cmd("EVAL", ACK, "1", STREAM, GROUP, item.entry_id, item.owner, str(item.deliveries))
    return result, acked


def unresolved(path, limit):
    """Audit all unresolved requests, including held ones."""
    return _page(path, limit, ready_only=False)


def _page(path, limit, *, ready_only):
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("page size must be between 1 and 1000")
    with closing(sqlite3.connect(path)) as db:
        return [row[0] for row in db.execute(HELD + """
            SELECT i.event_id FROM intent i
            WHERE (?=0 OR i.sku NOT IN (SELECT sku FROM held))
              AND NOT EXISTS (
                SELECT 1 FROM receipt r WHERE r.event_id=i.event_id
                  AND r.sku=i.sku AND r.units=i.units
            ) ORDER BY i.seq LIMIT ?
            """, (int(ready_only), limit))]


def sweep(path, limit=100):
    """Process one bounded page. Never ACK a delivery the sweep did not receive."""
    return [(event_id, resolve(path, event_id)) for event_id in _page(path, limit, ready_only=True)]
