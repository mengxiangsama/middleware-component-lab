#!/usr/bin/env python3
"""Real loopback HTTP and SQLite; synthetic carrier, no outside endpoint."""
from collections import Counter
from contextlib import closing
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread
from urllib.request import ProxyHandler, Request, build_opener


def create_schema(store):
    store.executescript("""
        CREATE TABLE intent (
            ref TEXT PRIMARY KEY, sale TEXT NOT NULL, leg INTEGER NOT NULL,
            state TEXT NOT NULL, waybills TEXT, UNIQUE(sale, leg)
        ) STRICT;
        CREATE TABLE receipt_inbox (
            seq INTEGER PRIMARY KEY, ref TEXT NOT NULL, incoming TEXT NOT NULL,
            outcome TEXT CHECK(outcome IN ('MATCH', 'CONFLICT')),
            UNIQUE(ref, incoming)
        ) STRICT;
        CREATE INDEX pending_receipts ON receipt_inbox(ref, seq) WHERE outcome IS NULL;
        CREATE TABLE receipt_conflict (
            ref TEXT NOT NULL, accepted TEXT, incoming TEXT NOT NULL,
            first_seen_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(ref, incoming)
        ) STRICT;
    """)


def read_intent(db, ref):
    with closing(sqlite3.connect(db)) as store:
        return store.execute("SELECT state, waybills FROM intent WHERE ref=?", (ref,)).fetchone()


def _receipt_status(store, ref):
    """Read the intent and all local evidence in one SQLite snapshot."""
    row = store.execute("""
        SELECT i.state, i.waybills,
               EXISTS(SELECT 1 FROM receipt_conflict c WHERE c.ref=i.ref),
               COUNT(b.seq), COUNT(b.outcome),
               COUNT(CASE WHEN b.outcome='MATCH' THEN 1 END),
               MIN(CASE WHEN b.outcome='MATCH' THEN b.incoming END)
        FROM intent i LEFT JOIN receipt_inbox b ON b.ref=i.ref
        WHERE i.ref=? GROUP BY i.ref, i.state, i.waybills
    """, (ref,)).fetchone()
    if row is None:
        return "NOT_STARTED"
    state, snapshot, conflict, total, processed, matched, incoming = row
    pending = total > processed
    # INCONSISTENT blocks even pending writes. A normal conflict can still
    # receive further evidence, but must never be reported as FOUND.
    if state == "READY":
        return "INCONSISTENT" if snapshot is not None or total or conflict else "NOT_STARTED"
    if state == "UNKNOWN":
        if snapshot is not None or processed or conflict:
            return "INCONSISTENT"
        return "PENDING_RECEIPT" if pending else "UNKNOWN"
    if state != "WAYBILL_CREATED" or matched > 1:
        return "INCONSISTENT"
    if matched == 1 and not matches(snapshot, incoming):
        return "INCONSISTENT"
    if pending:
        # A legacy snapshot can acquire its first MATCH via an actual receipt.
        return "PENDING_RECEIPT"
    if conflict or processed != matched or not matched:
        return "REVIEW_REQUIRED"
    return "FOUND"


def recovery_status(db, ref):
    with closing(sqlite3.connect(db)) as store:
        status = _receipt_status(store, ref)
    return "REVIEW_REQUIRED" if status == "INCONSISTENT" else status


def post(base, path, ref):
    call = Request(base + path, json.dumps({"orderId": ref}).encode(),
                   {"Content-Type": "application/json"}, method="POST")
    try:
        # Neither proxy routing nor a real carrier belongs in this local lab.
        with build_opener(ProxyHandler({})).open(call, timeout=2) as response:
            outer = json.load(response)
        if isinstance(outer, dict) and outer.get("apiResultCode") == "A1000":
            inner = json.loads(outer.get("apiResultData", "null"))
            return inner if isinstance(inner, dict) else {}
    except (HTTPException, OSError, ValueError, TypeError):
        pass
    return {}


def canonical_receipt(ref, body):
    """Validate and normalize without looking up or writing any intent."""
    if body.get("success") is not True:
        return None
    data = body.get("msgData")
    if not isinstance(data, dict) or data.get("orderId") != ref:
        return None
    bills = data.get("waybillNoInfoList")
    if not isinstance(bills, list):
        return None
    grouped = {"parent": [], "child": [], "return": []}
    kinds = {"1": "parent", "2": "child", "3": "return"}
    seen = set()
    for item in bills:
        if not isinstance(item, dict):
            return None
        kind, no = item.get("waybillType"), item.get("waybillNo")
        # The referenced spec uses strings in its table and integers in examples.
        if type(kind) not in (int, str) or str(kind) not in kinds:
            return None
        if not isinstance(no, str) or not no.strip() or no in seen:
            return None
        seen.add(no)
        grouped[kinds[str(kind)]].append(no)
    if len(grouped["parent"]) != 1:
        return None
    for numbers in grouped.values():
        numbers.sort()  # Receipt order is irrelevant; original number strings remain exact.
    return json.dumps(grouped, sort_keys=True)


def stage_receipt(db, ref, body):
    """Commit one validated, canonical receipt before trying to apply it."""
    incoming = canonical_receipt(ref, body)
    if incoming is None:
        return None
    with closing(sqlite3.connect(db, autocommit=False)) as store, store:
        store.execute("""
            INSERT INTO receipt_inbox(ref, incoming)
            SELECT ref, ? FROM intent WHERE ref=? AND state IN ('UNKNOWN', 'WAYBILL_CREATED')
            ON CONFLICT(ref, incoming) DO NOTHING
        """, (incoming, ref))
        row = store.execute("SELECT seq FROM receipt_inbox WHERE ref=? AND incoming=?",
                            (ref, incoming)).fetchone()
        return row[0] if row else None


def _unique_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate snapshot key")
    return data


def matches(stored, incoming):
    try:
        snapshot = json.loads(stored, object_pairs_hook=_unique_keys)
        grouped = json.loads(incoming, object_pairs_hook=_unique_keys)
        roles = {"parent", "child", "return"}
        if not all(isinstance(obj, dict) and set(obj) == roles for obj in (snapshot, grouped)):
            return False
        if not all(isinstance(obj[k], list) for obj in (snapshot, grouped) for k in roles):
            return False
        numbers = [number for role in roles for number in grouped[role]]
        return (len(grouped["parent"]) == 1
                and all(isinstance(no, str) and no.strip() for no in numbers)
                and len(numbers) == len(set(numbers))
                and all(sorted(snapshot[k]) == grouped[k] for k in roles))
    except (ValueError, TypeError, RecursionError):
        return False  # Preserve unreadable legacy data for review, too.


def apply_pending(store, ref):
    """Inside a single caller-owned write transaction, in receipt commit order."""
    if not store.in_transaction:
        raise RuntimeError("receipt processing requires a transaction")
    if _receipt_status(store, ref) == "INCONSISTENT":
        return False
    rows = store.execute("""
        SELECT seq, incoming FROM receipt_inbox
        WHERE ref=? AND outcome IS NULL ORDER BY seq
    """, (ref,)).fetchall()
    for seq, incoming in rows:
        store.execute("""
            UPDATE intent SET state='WAYBILL_CREATED', waybills=?
            WHERE ref=? AND state='UNKNOWN'
        """, (incoming, ref))
        stored = store.execute("SELECT state, waybills FROM intent WHERE ref=?", (ref,)).fetchone()
        if stored is None or stored[0] != "WAYBILL_CREATED":
            raise RuntimeError("receipt has no eligible intent")
        outcome = "MATCH" if matches(stored[1], incoming) else "CONFLICT"
        if outcome == "CONFLICT":
            store.execute("""
                INSERT INTO receipt_conflict(ref, accepted, incoming) VALUES (?, ?, ?)
                ON CONFLICT(ref, incoming) DO NOTHING
            """, (ref, stored[1], incoming))
        changed = store.execute("""
            UPDATE receipt_inbox SET outcome=? WHERE seq=? AND ref=? AND outcome IS NULL
        """, (outcome, seq, ref)).rowcount
        if changed != 1:
            raise RuntimeError("lost pending receipt")
    return True


def drain(db, ref, seq=None):
    # Acquire the writer before reading the queue. No HTTP inside this transaction.
    with closing(sqlite3.connect(db, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)) as store, store:
        store.execute("BEGIN IMMEDIATE")
        if not apply_pending(store, ref):
            return False
        if seq is not None:
            row = store.execute("SELECT outcome FROM receipt_inbox WHERE ref=? AND seq=?",
                                (ref, seq)).fetchone()
            return row == ("MATCH",)


def accept(db, ref, body):
    """Compare this receipt only. Use reconcile() for the whole intent."""
    seq = stage_receipt(db, ref, body)
    return seq is not None and drain(db, ref, seq)


def resume(db, ref):
    status = recovery_status(db, ref)
    if status == "PENDING_RECEIPT":
        drain(db, ref)
        status = recovery_status(db, ref)  # A newer pending row also blocks progress.
    return status


def mark_unknown(db, ref):
    with closing(sqlite3.connect(db, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)) as store, store:
        store.execute("BEGIN IMMEDIATE")
        if _receipt_status(store, ref) != "NOT_STARTED":
            return False
        # Commit a stable intent and mark uncertainty BEFORE the first network call.
        sent = store.execute("UPDATE intent SET state='UNKNOWN' WHERE ref=? AND state='READY'",
                             (ref,)).rowcount
    return sent == 1


def start(db, base, ref):
    if not mark_unknown(db, ref):
        return "NO_CREATE"
    body = post(base, "/create", ref)
    accept(db, ref, body)
    status = resume(db, ref)
    if status == "UNKNOWN" and body.get("success") is False and body.get("errorCode") == "8016":
        return "QUERY_REQUIRED"
    return status


def reconcile(db, base, ref, attempts=2):
    status = resume(db, ref)
    for _ in range(attempts):
        if status != "UNKNOWN":
            break
        accept(db, ref, post(base, "/query", ref))
        status = resume(db, ref)
    return status


def verify(db):
    with closing(sqlite3.connect(db)) as store, store:
        create_schema(store)
        store.executemany("INSERT INTO intent VALUES (?, 'sale-demo', ?, 'READY', NULL)",
                          [("leg-1", 1), ("leg-2", 2)])

    remote = {"leg-2"}  # An already-created independent leg for the duplicate test.
    calls = Counter()

    def response(ref):
        return {"success": True, "msgData": {"orderId": ref, "waybillNoInfoList": [
            {"waybillType": 2, "waybillNo": ref + "-child"},
            {"waybillType": "3", "waybillNo": ref + "-return"},
            {"waybillType": 1, "waybillNo": ref + "-parent"},
        ]}}

    race_ref = "race-leg"
    race_a = {"success": True, "msgData": {"orderId": race_ref, "waybillNoInfoList": [
        {"waybillType": 2, "waybillNo": "child-B"},
        {"waybillType": "1", "waybillNo": "parent-A"},
        {"waybillType": "3", "waybillNo": "return-B"},
        {"waybillType": "2", "waybillNo": "child-A"},
        {"waybillType": 3, "waybillNo": "return-A"},
    ]}}

    def copy_receipt():
        return json.loads(json.dumps(race_a))

    receipt_cases = {"a": race_a, "b": copy_receipt(), "same": copy_receipt()}
    receipt_cases["b"]["msgData"]["waybillNoInfoList"][1]["waybillNo"] = "parent-B"
    receipt_cases["repeat-b"] = json.loads(json.dumps(receipt_cases["b"]))
    for variant in ("same", "repeat-b"):
        items = receipt_cases[variant]["msgData"]["waybillNoInfoList"]
        items.reverse()
        for item in items:
            kind = item["waybillType"]
            item["waybillType"] = str(kind) if type(kind) is int else int(kind)
    for kind, index in (("parent", 1), ("child", 0), ("return", 2)):
        receipt_cases[kind] = copy_receipt()
        receipt_cases[kind]["msgData"]["waybillNoInfoList"][index]["waybillNo"] += "-changed"

    class Carrier(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            ref = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["orderId"]
            key = (self.path, ref)
            calls[key] += 1
            if self.path == "/create" and ref not in remote:
                remote.add(ref)  # The carrier commits BEFORE the connection drops.
                self.connection.shutdown(socket.SHUT_WR)
                self.close_connection = True
                return
            if self.path in ("/legacy-receipt", "/legacy-conflict"):
                case = "same" if self.path == "/legacy-receipt" else "b"
                body = json.loads(json.dumps(receipt_cases[case]))
                body["msgData"]["orderId"] = ref
            elif self.path.startswith("/receipt/"):
                body = receipt_cases[self.path.rsplit("/", 1)[1]]
            elif self.path == "/create":
                body = {"success": False, "errorCode": "8016", "msgData": None}
            elif ref == "leg-1" and calls[key] <= 2:
                if calls[key] == 2:
                    self.send_error(503)
                    return
                body = {"success": True, "msgData": None}
            else:
                body = response(ref) if ref in remote else {"success": True, "msgData": None}
            data = json.dumps({"apiResultCode": "A1000", "apiResultData": json.dumps(body)}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Carrier) as server:
        t = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            assert reconcile(db, base, "leg-1") == "NOT_STARTED" and not calls
            assert start(db, base, "leg-1") == "UNKNOWN"
            assert read_intent(db, "leg-1") == ("UNKNOWN", None)
            assert "leg-1" in remote

            # The next worker uses new SQLite connections to read the same intent.
            assert start(db, base, "leg-1") == "NO_CREATE"
            assert reconcile(db, base, "leg-1") == "UNKNOWN"  # Empty, then 503.
            assert read_intent(db, "leg-1") == ("UNKNOWN", None)
            assert calls[("/query", "leg-1")] == 2
            assert not accept(db, "leg-1", response("leg-2"))  # Wrong reference.
            incomplete = response("leg-1")
            incomplete["msgData"]["waybillNoInfoList"].pop()  # No parent.
            assert not accept(db, "leg-1", incomplete)
            assert read_intent(db, "leg-1") == ("UNKNOWN", None)
            assert reconcile(db, base, "leg-1") == "FOUND"
            assert reconcile(db, base, "leg-1") == "FOUND"  # Replay; no new calls.
            assert start(db, base, "leg-2") == "QUERY_REQUIRED"  # HTTP 200 / A1000 / 8016.
            assert read_intent(db, "leg-2") == ("UNKNOWN", None)
            assert reconcile(db, base, "leg-2") == "FOUND"
            for ref in sorted(remote):
                state, raw = read_intent(db, ref)
                assert state == "WAYBILL_CREATED"
                assert json.loads(raw) == {kind: [ref + "-" + kind] for kind in ("parent", "child", "return")}
            assert remote == {"leg-1", "leg-2"}
            assert calls == {("/create", "leg-1"): 1, ("/query", "leg-1"): 3,
                             ("/create", "leg-2"): 1, ("/query", "leg-2"): 1}
            with closing(sqlite3.connect(db)) as store, store:
                store.execute("INSERT INTO intent VALUES (?, 'sale-race', 1, 'UNKNOWN', NULL)", (race_ref,))
            barrier, first_committed = Barrier(3), Event()
            observed, results, errors = {}, {}, []

            def query_worker(name):
                try:
                    observed[name] = read_intent(db, race_ref)
                    assert observed[name] == ("UNKNOWN", None)
                    receipt = post(base, "/receipt/" + name.lower(), race_ref)
                    assert receipt.get("success") is True
                    barrier.wait(timeout=3)  # Both real HTTP replies arrived before either local write.
                    if name == "B":
                        assert first_committed.wait(timeout=3)
                    results[name] = accept(db, race_ref, receipt)
                except BaseException as error:
                    errors.append(error)
                finally:
                    if name == "A":
                        first_committed.set()

            workers = [Thread(target=query_worker, args=(name,)) for name in ("A", "B")]
            for worker in workers:
                worker.start()
            try:
                barrier.wait(timeout=3)
            finally:
                first_committed.wait(timeout=3)
                for worker in workers:
                    worker.join(timeout=3)
                if any(worker.is_alive() for worker in workers):
                    barrier.abort()
                    first_committed.set()
                    for worker in workers:
                        worker.join(timeout=3)
            assert all(not worker.is_alive() for worker in workers)
            assert not errors, errors
            assert observed == {"A": ("UNKNOWN", None), "B": ("UNKNOWN", None)}
            assert results == {"A": True, "B": False}
            original = read_intent(db, race_ref)
            assert original[0] == "WAYBILL_CREATED"
            assert json.loads(original[1]) == {"parent": ["parent-A"],
                "child": ["child-A", "child-B"], "return": ["return-A", "return-B"]}

            def conflicts():
                with closing(sqlite3.connect(db)) as store:
                    return store.execute("""
                        SELECT ref, accepted, incoming, first_seen_utc FROM receipt_conflict
                        ORDER BY ref, incoming
                    """).fetchall()

            pending = conflicts()
            assert len(pending) == 1 and pending[0][:2] == (race_ref, original[1])
            assert json.loads(pending[0][2]) == dict(json.loads(original[1]), parent=["parent-B"])
            assert not accept(db, race_ref, post(base, "/receipt/repeat-b", race_ref))
            assert accept(db, race_ref, post(base, "/receipt/same", race_ref))
            assert conflicts() == pending  # Same B deduplicates, matching A never clears a conflict.
            with closing(sqlite3.connect(db)) as store:
                outcomes = store.execute("""
                    SELECT outcome FROM receipt_inbox WHERE ref=? ORDER BY seq
                """, (race_ref,)).fetchall()
                assert outcomes == [("MATCH",), ("CONFLICT",)]
            assert reconcile(db, base, race_ref) == "REVIEW_REQUIRED"
            assert start(db, base, race_ref) == "NO_CREATE"
            assert calls[("/query", race_ref)] == calls[("/create", race_ref)] == 0
            assert reconcile(db, base, "leg-1") == "FOUND"
            assert read_intent(db, race_ref) == original
            for kind in ("parent", "child", "return"):
                assert not accept(db, race_ref, post(base, "/receipt/" + kind, race_ref))
                assert read_intent(db, race_ref) == original
            assert len(conflicts()) == 4
            assert all(row[:2] == (race_ref, original[1]) for row in conflicts())
            assert all(calls[("/receipt/" + case, race_ref)] == 1 for case in receipt_cases)
            legacy = {"parent": ["parent-A"], "child": ["child-B", "child-A"],
                      "return": ["return-B", "return-A"]}
            with closing(sqlite3.connect(db)) as store, store:
                store.execute("INSERT INTO intent VALUES ('legacy-leg', 'sale-legacy', 1, 'WAYBILL_CREATED', ?)",
                              (json.dumps(legacy),))
            legacy_snapshot = read_intent(db, "legacy-leg")
            assert accept(db, "legacy-leg", post(base, "/legacy-receipt", "legacy-leg"))
            assert read_intent(db, "legacy-leg") == legacy_snapshot
            assert reconcile(db, base, "legacy-leg") == "FOUND"
            # The inbox survives a rejected evidence INSERT. Repeating the same
            # receipt is optional and cannot create another inbox entry.
            retry_body = post(base, "/legacy-conflict", "legacy-leg")
            prior = conflicts()
            with closing(sqlite3.connect(db)) as store, store:
                store.execute("""
                    CREATE TRIGGER fail_evidence AFTER INSERT ON receipt_conflict
                    BEGIN SELECT RAISE(ABORT, 'injected conflict write failure'); END
                """)
            try:
                accept(db, "legacy-leg", retry_body)
                raise AssertionError("conflict storage failure was hidden")
            except sqlite3.IntegrityError as exc:
                assert str(exc) == "injected conflict write failure"
            finally:
                with closing(sqlite3.connect(db)) as store, store:
                    store.execute("DROP TRIGGER fail_evidence")
            assert conflicts() == prior and read_intent(db, "legacy-leg") == legacy_snapshot
            assert recovery_status(db, "legacy-leg") == "PENDING_RECEIPT"
            assert not accept(db, "legacy-leg", retry_body)
            assert not accept(db, "legacy-leg", retry_body)
            retried = [c for c in conflicts() if c[0] == "legacy-leg"]
            assert len(retried) == 1 and retried[0][1] == legacy_snapshot[1]
            assert retried[0][2] == pending[0][2]  # Same incoming B, different reference.
            assert reconcile(db, base, "legacy-leg") == "REVIEW_REQUIRED"
            assert calls[("/legacy-conflict", "legacy-leg")] == 1
            assert calls[("/query", "legacy-leg")] == calls[("/create", "legacy-leg")] == 0
            # If the first commit fails there is nothing to replay locally.
            queued = "queued-leg"
            with closing(sqlite3.connect(db)) as store, store:
                store.execute("INSERT INTO intent VALUES (?, 'sale-queue', 1, 'UNKNOWN', NULL)", (queued,))
                store.execute("""
                    CREATE TRIGGER fail_inbox BEFORE INSERT ON receipt_inbox
                    BEGIN SELECT RAISE(ABORT, 'injected inbox failure'); END
                """)
            missing = response("leg-1")
            missing["msgData"]["waybillNoInfoList"][2]["waybillNo"] += "-changed"
            try:
                for ref, body in [(queued, response(queued)), ("leg-1", missing)]:
                    try:
                        accept(db, ref, body)
                        raise AssertionError("failed inbox insert was hidden")
                    except sqlite3.IntegrityError as exc:
                        assert str(exc) == "injected inbox failure"
            finally:
                with closing(sqlite3.connect(db)) as store, store:
                    store.execute("DROP TRIGGER fail_inbox")
            assert recovery_status(db, queued) == "UNKNOWN"
            with closing(sqlite3.connect(db)) as store:
                assert not store.execute("SELECT 1 FROM receipt_inbox WHERE ref=?", (queued,)).fetchall()
            # With A already stored, local reads still see A. The caller must
            # withhold acknowledgement and supply B again after the failed insert.
            assert recovery_status(db, "leg-1") == "FOUND"
            assert not accept(db, "leg-1", missing)
            assert recovery_status(db, "leg-1") == "REVIEW_REQUIRED"
            print("PASS B inbox insert ABORT with A on file -> FOUND; redeliver B -> REVIEW_REQUIRED")
            # Resend the missing receipt and queue another version before any processing.
            first, second = response(queued), response(queued)
            second["msgData"]["waybillNoInfoList"][2]["waybillNo"] += "-changed"
            seq = stage_receipt(db, queued, first)
            other = stage_receipt(db, queued, second)
            assert seq is not None and other is not None and seq < other
            assert stage_receipt(db, queued, second) == other
            assert read_intent(db, queued) == ("UNKNOWN", None)
            assert recovery_status(db, queued) == "PENDING_RECEIPT"
            assert reconcile(db, base, queued) == "REVIEW_REQUIRED"
            assert json.loads(read_intent(db, queued)[1])["parent"] == [queued + "-parent"]
            assert len([c for c in conflicts() if c[0] == queued]) == 1
            with closing(sqlite3.connect(db)) as store:
                assert store.execute("""
                    SELECT seq, outcome FROM receipt_inbox WHERE ref=? ORDER BY seq
                """, (queued,)).fetchall() == [(seq, "MATCH"), (other, "CONFLICT")]
            assert not any(ref == queued for _, ref in calls)
            print("PASS inbox insert ABORT -> UNKNOWN; redelivered A + B + B -> "
                  "2 receipts in order, 1 conflict, no HTTP")
            print("PASS evidence write: injected ABORT surfaced, original unchanged; "
                  "same receipt retried twice -> 1 conflict for second reference")
            print("PASS conflict review: reordered B + matching A -> 1 pending, REVIEW_REQUIRED; "
                  "3 distinct changes -> 4 rows; no create/query; unrelated leg FOUND")
            print("Two query threads each observed UNKNOWN and obtained real HTTP replies before writes: "
                  "A accepted=True, conflicting B accepted=False; independent SQLite snapshot keeps parent-A")
            print("HTTP receipt replay: reordered lists and int/string types=True; "
                  "changed parent/child/return=False; original snapshot unchanged")
            print("Legacy unsorted stored snapshot: same normalized waybill set=True; raw snapshot unchanged")
        finally:
            server.shutdown()
            t.join(timeout=2)
    assert not t.is_alive()
    assert server.socket.fileno() == -1
    print(f"SQLite {sqlite3.sqlite_version}: committed-but-lost=1 create/3 queries; "
          "empty+503=UNKNOWN; 8016=1 create/1 query; "
          "wrong ref/no parent rejected; original 2 legs, typed waybills, socket closed")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("verification requires assertions; disable Python optimization")
    with TemporaryDirectory(prefix="carrier-unknown-") as folder:
        verify(Path(folder) / "local.sqlite")
    assert not Path(folder).exists()
