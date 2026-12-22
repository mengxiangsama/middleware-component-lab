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


class Tickets:
    def __init__(self, path, target):
        self.path, self.target = path, target
        self.boot = uuid4().hex
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS event (incident_start TEXT, state TEXT, PRIMARY KEY (incident_start,state));
                CREATE TABLE IF NOT EXISTS ticket (id INTEGER PRIMARY KEY, opened REAL NOT NULL, closed REAL);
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
                db.execute("""INSERT INTO ticket(opened)
                           SELECT ? WHERE NOT EXISTS (SELECT 1 FROM ticket WHERE closed IS NULL)""",
                           (now,))

    def begin_probe(self, ticket_id):
        # The owned worker asks for proof only after a durable ticket exists.
        with closing(sqlite3.connect(self.path)) as db:
            found = db.execute("SELECT 1 FROM ticket WHERE id=? AND closed IS NULL",
                               (ticket_id,)).fetchone()
        return Probe(self.boot, ticket_id, self.target, time.monotonic()) if found else None

    def accept_probe(self, probe, observed_target, status):
        # Internal worker result, not an assertion accepted from the webhook.
        # Check boot identity before interpreting the local monotonic clock.
        if probe.boot != self.boot or observed_target != probe.target or probe.target != self.target:
            return False
        now = time.monotonic()
        if status != 200 or not 0 <= now - probe.started <= 4:
            return False
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("""UPDATE ticket SET closed=? WHERE id=? AND closed IS NULL""",
                              (now, probe.ticket_id)).rowcount == 1

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT id,closed IS NOT NULL FROM ticket ORDER BY id").fetchall()
