"""Ticket handling for a trusted, single-environment orders authority feed."""
from contextlib import closing
import json
import math
import sqlite3
import time
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener


TARGET = "OrdersApprovedTargetUnconfirmed"
UNKNOWN = "OrdersRosterAuthorityUnknown"
PROOF = "orders:approved_target_success_seconds"
MAX_AGE = 5  # Seconds. The local example scrapes and evaluates every second.


def record(path, source, message):
    """Commit the whole delivery before acknowledging. A resolution starts a review."""
    if (not source or message["receiver"] != "orders-webhook"
            or message["truncatedAlerts"] != 0 or not message["alerts"]):
        raise ValueError("invalid delivery")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS roster_incident(
                source TEXT, labels TEXT, started TEXT, instance TEXT,
                state TEXT NOT NULL CHECK(state IN ('open','review','closed','unknown','ended')),
                review_after REAL, successful_scrape REAL,
                PRIMARY KEY(source, labels, started)
            ) WITHOUT ROWID
        """)
        for alert in message["alerts"]:
            labels = alert["labels"]
            kind, instance = labels["alertname"], labels.get("instance")
            status, started = alert["status"], alert["startsAt"]
            if (not isinstance(started, str) or not started or status not in ("firing", "resolved")
                    or kind not in (TARGET, UNKNOWN)
                    or (kind == TARGET and (not isinstance(instance, str) or not instance))
                    or (kind == UNKNOWN and "instance" in labels)):
                raise ValueError("unexpected alert")
            key = (source, json.dumps(labels, sort_keys=True), started)
            initial, final = ("open", "review") if kind == TARGET else ("unknown", "ended")
            db.execute("""INSERT INTO roster_incident VALUES(?,?,?,?,?,NULL,NULL)
                          ON CONFLICT DO NOTHING""", (*key, instance, initial))
            if status == "resolved":
                # Even resolved-first delivery needs independent proof. A replay must
                # neither postpone the original review nor reopen a closed episode.
                db.execute("""UPDATE roster_incident SET state=?,review_after=?
                              WHERE source=? AND labels=? AND started=? AND state=?""",
                           (final, time.time(), *key, initial))


def confirmed(url):
    """Return actual successful scrape times, never the API's query evaluation time."""
    opener = build_opener(ProxyHandler({}))
    with opener.open(url + "query?" + urlencode({"query": PROOF}), timeout=3) as response:
        body = json.load(response)
    if (body["status"] != "success" or body.get("warnings")
            or body["data"]["resultType"] != "vector"):
        raise ValueError("incomplete evidence")
    samples = {}
    for row in body["data"]["result"]:
        instance = row["metric"]["instance"]
        stamp = float(row["value"][1])
        if (row["metric"] != {"__name__": PROOF, "instance": instance}
                or not instance or instance in samples or not math.isfinite(stamp)):
            raise ValueError("ambiguous evidence")
        samples[instance] = stamp
    return samples


def reconcile(path, source, url):
    """The caller binds each source to its own Prometheus endpoint. Retry query failures."""
    samples = confirmed(url)  # Outside the SQLite lock. Query failure leaves reviews intact.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        changed = 0
        for instance, stamp in samples.items():
            if 0 <= now - stamp <= MAX_AGE:
                changed += db.execute("""
                    UPDATE roster_incident SET state='closed',successful_scrape=?
                    WHERE source=? AND instance=? AND state='review' AND review_after < ?
                """, (stamp, source, instance, stamp)).rowcount
    return changed
