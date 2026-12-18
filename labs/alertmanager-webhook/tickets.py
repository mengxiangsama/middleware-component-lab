"""Local ticket state for the fixed orders coverage rule. Trusted input only."""
import json
import sqlite3
from contextlib import closing


def record(path, source, message):
    if (message["receiver"] != "orders-webhook" or message["truncatedAlerts"] != 0
            or not message["alerts"]):
        raise ValueError("Unexpected receiver, truncated or empty delivery")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS incidents(
                source TEXT NOT NULL, labels TEXT NOT NULL, started TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('open','closed','resolved_first')),
                PRIMARY KEY(source, labels, started)
            )
        """)
        opened = closed = 0
        for alert in message["alerts"]:
            labels = alert["labels"]
            if (labels["alertname"] != "OrdersScrapeUnconfirmed" or labels["job"] != "orders"
                    or labels["instance"] not in ("orders-a", "orders-b") or not alert["startsAt"]):
                raise ValueError("Unexpected alert identity")
            key = (source, json.dumps(labels, sort_keys=True), alert["startsAt"])
            if alert["status"] == "firing":
                opened += db.execute("""
                    INSERT INTO incidents VALUES(?,?,?, 'open')
                    ON CONFLICT(source, labels, started) DO NOTHING
                """, key).rowcount
            elif alert["status"] == "resolved":
                # Keep a tombstone even if recovery arrived before the first firing.
                db.execute("""
                    INSERT INTO incidents VALUES(?,?,?, 'resolved_first')
                    ON CONFLICT(source, labels, started) DO NOTHING
                """, key)
                closed += db.execute("""
                    UPDATE incidents SET state='closed'
                    WHERE source=? AND labels=? AND started=? AND state='open'
                """, key).rowcount
            else:
                raise ValueError("Unknown alert status")
    return opened, closed
