"""Collect a bounded shift window on demand. Never reuse data after a failed query."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import re
from threading import Thread

import pymysql

LEDGER = Path(__file__).resolve().parents[1] / "mysql-shipment-shift-coverage"
COVERAGE = (LEDGER / "coverage.sql").read_text()
CUTOVER = (LEDGER / "cutover.sql").read_text()
STATES = {"REPORTED": "reported", "PENDING": "pending", "OVERDUE_NO_RECEIPT": "overdue"}


def parse_schedule(raw, start, end):
    """One small independently published UTC manifest for the complete audit window."""
    expected = defaultdict(list)
    seen = set()
    for line in raw.decode("ascii").splitlines():
        warehouse, slot, due, revision = line.split(",")
        if not all(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?", stamp)
                   for stamp in (slot, due)):
            raise ValueError("use UTC timestamps without offset, up to microseconds")
        slot, due = datetime.fromisoformat(slot), datetime.fromisoformat(due)
        if (not re.fullmatch("[a-z0-9_-]{1,24}", warehouse)
                or not start <= slot < end or due <= slot
                or not re.fullmatch("[0-9]{1,20}", revision) or int(revision) >= 2**64
                or (warehouse, slot) in seen):
            raise ValueError("invalid schedule row")
        seen.add((warehouse, slot))
        expected[warehouse].append((slot, due, int(revision)))
    if not expected:
        raise ValueError("empty schedule")
    return expected


def collect(cfg, start, end, expected=None, *, schedule_file=None):
    """Use either fixed input revisions or an independent manifest of effective schedule epochs."""
    if (expected is None) == (schedule_file is None):
        raise ValueError("select one schedule source")
    if schedule_file is not None:
        raw = schedule_file.read_bytes()
        expected = parse_schedule(raw, start, end)
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute("SELECT UTC_TIMESTAMP(6)")
        checked = cur.fetchone()[0]
        if not start <= checked < end:
            raise ValueError("check the active audit window")
        query = COVERAGE if schedule_file is None else CUTOVER
        cur.execute(query, dict(window_start=start, window_end=end, checked_at=checked))
        rows = cur.fetchall()
    if schedule_file is not None:
        if schedule_file.read_bytes() != raw:
            raise ValueError("manifest changed during ledger read")
        rows = [(w, slot, state, count, due, rev) for w, rev, slot, state, count, due in rows]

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
def exporter(cfg, start, end, expected=None, *, schedule_file=None):
    """Loopback-only test endpoint. Send a complete snapshot or fail the scrape."""
    class Metrics(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            try:
                body = collect(cfg, start, end, expected, schedule_file=schedule_file)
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
