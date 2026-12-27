"""Single approved target lab; alert receipts never act as recovery evidence."""
import sqlite3
from contextlib import closing
from dataclasses import dataclass
import time
from uuid import uuid4


@dataclass(frozen=True)
class Probe:
    boot: str
    ticket_id: int
    target: str
    started: float
    request_id: str
    instance_uid: str | None = None


class Tickets:
    MAX_PROBE_AGE_SECONDS = 4

    def __init__(self, path, target, approved_uid=None):
        self.path, self.target = path, target
        self.approved_uid = approved_uid
        self.boot = uuid4().hex
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS event (incident_start TEXT, state TEXT, PRIMARY KEY (incident_start,state));
                CREATE TABLE IF NOT EXISTS ticket (id INTEGER PRIMARY KEY, opened REAL NOT NULL, closed REAL);
                CREATE TABLE IF NOT EXISTS ticket_identity (
                    ticket_id INTEGER PRIMARY KEY, instance_uid TEXT NOT NULL,
                    FOREIGN KEY (ticket_id) REFERENCES ticket(id));
                CREATE TABLE IF NOT EXISTS latest_probe (
                    ticket_id INTEGER PRIMARY KEY REFERENCES ticket(id), request_id TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS only_one_open ON ticket((1)) WHERE closed IS NULL;
            """)

    def receipt(self, row, now):
        if (row["labels"].get("job"), row["labels"].get("instance"),
                row["labels"].get("monitor")) != ("orders", self.target, "orders-lab"):
            return
        stamp, status = row["startsAt"], row["status"]
        if not stamp or status not in ("firing", "resolved"):
            return
        with closing(sqlite3.connect(self.path)) as db, db:
            added = db.execute("INSERT OR IGNORE INTO event VALUES (?,?)", (stamp,status)).rowcount
            if added and status == "firing":
                cursor = db.execute("""INSERT INTO ticket(opened)
                           SELECT ? WHERE NOT EXISTS (SELECT 1 FROM ticket WHERE closed IS NULL)""",
                           (now,))
                if cursor.rowcount == 1 and self.approved_uid is not None:
                    db.execute("INSERT INTO ticket_identity VALUES (?,?)",
                               (cursor.lastrowid, self.approved_uid))

    def begin_probe(self, ticket_id):
        # The owned worker asks for proof only after a durable ticket exists.
        with closing(sqlite3.connect(self.path)) as db, db:
            # Serialize registration with closure. Never hold the writer during HTTP.
            db.execute("BEGIN IMMEDIATE")
            found = db.execute("""SELECT instance_uid FROM ticket LEFT JOIN ticket_identity
                               ON ticket.id=ticket_identity.ticket_id
                               WHERE ticket.id=? AND ticket.closed IS NULL""",
                               (ticket_id,)).fetchone()
            if found is None or (self.approved_uid is not None and found[0] is None):
                return None
            request_id = uuid4().hex
            db.execute("""INSERT INTO latest_probe(ticket_id, request_id) VALUES (?, ?)
                       ON CONFLICT(ticket_id) DO UPDATE SET request_id=excluded.request_id""",
                       (ticket_id, request_id))
        return Probe(self.boot, ticket_id, self.target, time.monotonic(), request_id, found[0])

    def accept_probe(self, probe, observed_target, status, observed_uid=None):
        # Internal worker result, not an assertion accepted from the webhook.
        # Check boot identity before interpreting the local monotonic clock.
        if probe is None or probe.boot != self.boot or observed_target != probe.target or probe.target != self.target:
            return False
        if probe.instance_uid != observed_uid or (self.approved_uid is not None and observed_uid is None):
            return False
        if status != 200 or not 0 <= time.monotonic() - probe.started <= self.MAX_PROBE_AGE_SECONDS:
            return False
        with closing(sqlite3.connect(self.path)) as db, db:
            # A different writer can hold SQLite longer than the probe is valid.
            # Acquire the writer slot before deciding whether the evidence still counts.
            db.execute("BEGIN IMMEDIATE")
            now = time.monotonic()
            if not 0 <= now - probe.started <= self.MAX_PROBE_AGE_SECONDS:
                return False
            return db.execute("""UPDATE ticket SET closed=? WHERE id=? AND closed IS NULL
                              AND (SELECT request_id FROM latest_probe WHERE ticket_id=ticket.id) = ?
                              AND (SELECT instance_uid FROM ticket_identity WHERE ticket_id=ticket.id) IS ?""",
                              (now, probe.ticket_id, probe.request_id, probe.instance_uid)).rowcount == 1

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT id,closed IS NOT NULL FROM ticket ORDER BY id").fetchall()
