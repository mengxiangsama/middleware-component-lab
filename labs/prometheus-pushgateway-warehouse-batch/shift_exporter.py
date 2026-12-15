"""Collect a bounded shift window on demand. Never reuse data after a failed query."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import re
from threading import Thread

import pymysql

COVERAGE = (Path(__file__).resolve().parents[1] / "mysql-shipment-shift-coverage" /
            "coverage.sql").read_text()
STATES = {"REPORTED": "reported", "PENDING": "pending", "OVERDUE_NO_RECEIPT": "overdue"}


def collect(cfg, start, end, expected):
    """UTC [start, end); expected maps each warehouse to (start, deadline, input revision) tuples."""
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT UTC_TIMESTAMP(6)")
        checked = cur.fetchone()[0]
        if not start <= checked < end:
            raise ValueError("check the active audit window")
        cur.execute(COVERAGE, dict(window_start=start, window_end=end, checked_at=checked))
        rows = cur.fetchall()

    observed = defaultdict(dict)
    unexpected = set()
    due = {}
    for warehouse, slot, status, count, deadline, revision in rows:
        if warehouse not in expected:
            unexpected.add(warehouse)
            continue
        if slot in observed[warehouse]:
            raise ValueError("duplicate slot")
        if status not in STATES or (count is None) != (status != "REPORTED"):
            raise ValueError("inconsistent receipt")
        observed[warehouse][slot] = (deadline, revision, STATES[status])
        # Choose the planned shift first. A missing receipt must shadow older successes.
        if deadline <= checked and (warehouse not in due or slot > due[warehouse][0]):
            due[warehouse] = (slot, count)

    lines = ["# TYPE shipment_shift_plan_valid gauge", "# TYPE shipment_shift_count gauge"]
    lines.extend(["# TYPE shipment_shift_due_reported gauge",
                  "# TYPE shipment_shift_due_unmatched gauge",
                  "# TYPE shipment_shift_unexpected_warehouses gauge",
                  f"shipment_shift_unexpected_warehouses {len(unexpected)}"])
    for warehouse, slots in expected.items():
        if not re.fullmatch("[a-z0-9_-]+", warehouse):
            raise ValueError("invalid warehouse")
        actual = observed[warehouse]
        signatures = {(slot, due, revision) for slot, (due, revision, _) in actual.items()}
        valid = bool(slots) and signatures == set(slots) and len(actual) == len(slots)
        lines.append(f'shipment_shift_plan_valid{{warehouse="{warehouse}"}} {int(valid)}')
        if valid:
            counts = Counter(state for _, _, state in actual.values())
            for state in STATES.values():
                lines.append(f'shipment_shift_count{{warehouse="{warehouse}",state="{state}"}} {counts[state]}')
            if warehouse in due:
                _, count = due[warehouse]
                lines.append(f'shipment_shift_due_reported{{warehouse="{warehouse}"}} {int(count is not None)}')
                # MySQL BIGINT UNSIGNED has a larger exact range than a Prometheus float sample.
                if count is not None and 0 <= count < 2**53:
                    lines.append(f'shipment_shift_due_unmatched{{warehouse="{warehouse}"}} {count}')
    return ("\n".join(lines) + "\n").encode("ascii")


@contextmanager
def exporter(cfg, start, end, expected):
    """Loopback-only test endpoint. Send a complete snapshot or fail the scrape."""
    class Metrics(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            try:
                body = collect(cfg, start, end, expected)
            except (pymysql.MySQLError, OSError, ValueError):
                self.send_error(503, "shift ledger unavailable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Metrics) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()
