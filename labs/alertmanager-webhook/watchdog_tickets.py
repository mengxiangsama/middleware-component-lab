"""Single approved target lab; alert receipts never act as recovery evidence."""
import sqlite3
from contextlib import closing
import time


class Tickets:
    def __init__(self, path, target):
        self.path, self.target = path, target
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE event (incident_start TEXT, state TEXT, PRIMARY KEY (incident_start,state));
                CREATE TABLE ticket (id INTEGER PRIMARY KEY, opened REAL NOT NULL, closed REAL);
                CREATE UNIQUE INDEX only_one_open ON ticket((1)) WHERE closed IS NULL;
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

    def accept_probe(self, ticket_id, target, status, started):
        # Called by the owned probe worker, never from the alert webhook. This lab
        # is single-host; a monotonic timestamp is not a cross-host durable clock.
        now = time.monotonic()
        if target != self.target or status != 200 or not 0 <= now - started <= 4:
            return False
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("""UPDATE ticket SET closed=? WHERE id=? AND closed IS NULL
                                 AND opened<=?""", (now,ticket_id,started)).rowcount == 1

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT id,closed IS NOT NULL FROM ticket ORDER BY id").fetchall()
