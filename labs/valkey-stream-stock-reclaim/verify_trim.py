"""Exact trimming of read and unread Valkey wakeups with an independent SQLite audit."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

from intents import GROUP, STREAM, accept, consume, held_skus, initialize_inbox, resolve, sweep, unresolved, wake
from reservation import decide
from verify import run_case
from verify_recovery import kill_parked


def equal(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def rejected(error, fragment, action):
    try:
        action()
    except error as exc:
        if fragment not in str(exc):
            raise
    else:
        raise AssertionError("expected " + fragment)


def receive(cmd, owner):
    [(stream, [entry])] = cmd("XREADGROUP", "GROUP", GROUP, owner, "COUNT", "1", "STREAMS", STREAM, ">")
    equal(stream, STREAM)
    return entry


def pending(cmd):
    return cmd("XPENDING", STREAM, GROUP)[0]


def state(db, sku):
    units, = db.execute("SELECT units FROM stock WHERE sku=?", (sku,)).fetchone()
    receipts = db.execute("""SELECT event_id,units,result FROM receipt
                             WHERE sku=? ORDER BY event_id""", (sku,)).fetchall()
    return units, receipts


def interrupted_intake(cmd, path, channel):
    channel.send(accept(path, "unsent", "gray", 2))
    if not channel.poll(15):
        raise TimeoutError("parent did not stop intake")
    if channel.recv() == "resume":
        wake(cmd, "unsent")


def trim(path, cmd, reader):
    for event, sku in [("picked", "red"), ("debited", "blue"), ("unread", "green")]:
        equal(accept(path, event, sku, 2), "accepted")

    def before_send(result):
        equal(result, "accepted")
        equal(reader.execute("SELECT sku,units FROM intent WHERE event_id='unsent'").fetchone(),
              ("gray", 2))
        equal(state(reader, "gray"), (7, []))
        equal(cmd("XLEN", STREAM), 0)

    kill_parked(interrupted_intake, (cmd, path), "before_xadd", before_send)
    equal(cmd("XLEN", STREAM), 0)
    equal(accept(path, "unsent", "gray", 2), "replay")
    print("PASS SIGKILL after acceptance before XADD: intent visible, stream empty, retry replay")
    equal(accept(path, "picked", "red", 2), "replay")
    rejected(ValueError, "changed request", lambda: accept(path, "picked", "red", 3))
    rejected(ValueError, "changed request", lambda: accept(path, "picked", "blue", 2))
    rejected(LookupError, "unknown SKU", lambda: accept(path, "bad", "unknown", 2))

    picked = wake(cmd, "picked")
    committed = wake(cmd, "debited")
    unread = wake(cmd, "unread")
    first = receive(cmd, "slow")
    second = receive(cmd, "fast")
    equal(first, [picked, ["event_id", "picked"]])
    equal(second, [committed, ["event_id", "debited"]])
    equal(resolve(path, "debited"), "RESERVED")  # Intentionally stop before ACK.
    equal(state(reader, "blue"), (5, [("debited", 2, "RESERVED")]))
    equal(cmd("XTRIM", STREAM, "MAXLEN", "=", "0"), 3)
    equal(cmd("XLEN", STREAM), 0)
    equal(pending(cmd), 2)
    cursor, entries, deleted = cmd("XAUTOCLAIM", STREAM, GROUP, "replacement", "0", "0-0", "COUNT", "10")
    equal((cursor, entries, deleted), ("0-0", [], [picked, committed]))
    equal(unread in deleted, False)
    equal(pending(cmd), 0)
    equal(cmd("XREADGROUP", "GROUP", GROUP, "replacement", "STREAMS", STREAM, ">"), None)
    equal(unresolved(path, 10), ["picked", "unread", "unsent"])
    for sku in ("red", "green", "gray"):
        equal(state(reader, sku), (7, []))
    print("PASS trimmed=3 deleted IDs=2 unread ID absent, pending=0 yet unresolved=3")

    # The second write fails after its stock UPDATE. The first decision must survive.
    reader.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON receipt
                      WHEN NEW.event_id='unread'
                      BEGIN SELECT RAISE(ABORT, 'receipt unavailable'); END""")
    rejected(sqlite3.IntegrityError, "receipt unavailable", lambda: sweep(path, 2))
    equal(state(reader, "red"), (5, [("picked", 2, "RESERVED")]))
    equal(state(reader, "green"), (7, []))
    equal(state(reader, "gray"), (7, []))
    equal(unresolved(path, 10), ["unread", "unsent"])
    reader.execute("DROP TRIGGER fail_second")
    print("PASS sweep interrupted: first debit kept, second rolled back, two unresolved")
    equal(sweep(path, 2), [("unread", "RESERVED"), ("unsent", "RESERVED")])
    equal(sweep(path, 2), [])
    rejected(RuntimeError, "no longer owned", lambda: consume(cmd, path, "slow", first))
    for event, sku in [("picked", "red"), ("debited", "blue"),
                       ("unread", "green"), ("unsent", "gray")]:
        equal(state(reader, sku), (5, [(event, 2, "RESERVED")]))
        wake(cmd, event)
        equal(consume(cmd, path, "late", receive(cmd, "late")), ("RESERVED", 1))
        equal(state(reader, sku), (5, [(event, 2, "RESERVED")]))
    equal(pending(cmd), 0)
    print("PASS retry handled 2 then 0, four SKUs 7->5 each, late deliveries ACK=4, receipts=4")


def overlap(path, cmd, reader):
    equal(accept(path, "race", "last", 1), "accepted")
    wake(cmd, "race")
    entry = receive(cmd, "consumer")
    [candidate] = unresolved(path, 1)
    # Both paths already selected the same event. Neither selection grants the debit.
    gate = Barrier(2, timeout=4)

    def scan():
        gate.wait()
        return resolve(path, candidate)

    def deliver():
        gate.wait()
        return consume(cmd, path, "consumer", entry)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(scan), pool.submit(deliver)
        equal(a.result(timeout=8), "RESERVED")
        equal(b.result(timeout=8), ("RESERVED", 1))
    equal(state(reader, "last"), (0, [("race", 1, "RESERVED")]))
    equal(sweep(path), [])
    equal(accept(path, "empty", "last", 1), "accepted")
    wake(cmd, "empty")
    held = receive(cmd, "held")
    equal(sweep(path), [("empty", "SHORT")])
    equal(pending(cmd), 1)  # Recovery by ID does not acknowledge someone else's delivery.
    equal(consume(cmd, path, "held", held), ("SHORT", 1))
    reader.execute("UPDATE stock SET units=8 WHERE sku='last'")
    wake(cmd, "empty")
    equal(consume(cmd, path, "late", receive(cmd, "late")), ("SHORT", 1))
    equal(state(reader, "last"), (8, [("empty", 1, "SHORT"), ("race", 1, "RESERVED")]))
    print("PASS concurrent scan and delivery: one debit, one receipt; sweep left pending=1, SHORT after restock kept 8")


def guards(path, cmd, reader):
    # Reject a stray wakeup, and force a receipt constraint failure after a stock update.
    wake(cmd, "no-record")
    orphan = receive(cmd, "check")
    rejected(LookupError, "unknown request", lambda: consume(cmd, path, "check", orphan))
    cmd("XADD", STREAM, "*", "event_id", "race", "units", "9")
    bad = receive(cmd, "check")
    rejected(ValueError, "single event_id", lambda: consume(cmd, path, "check", bad))
    equal(pending(cmd), 2)
    with closing(sqlite3.connect(path)) as writer:
        def bypass():
            with writer:
                writer.execute("BEGIN IMMEDIATE")
                decide(writer, "no-record", "red", 2)
        rejected(sqlite3.IntegrityError, "receipt must match", bypass)
    equal(state(reader, "red"), (5, [("picked", 2, "RESERVED")]))
    equal(reader.execute("SELECT count(*) FROM receipt").fetchone(), (6,))
    equal(unresolved(path, 10), [])
    print("PASS unaccepted request and malformed wakeup pending=2; unmatched receipt rolled back")


def exercise(path, cmd):
    initialize_inbox(path)
    equal(cmd("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM"), "OK")
    with closing(sqlite3.connect(path, isolation_level=None)) as reader:
        reader.executemany("INSERT INTO stock VALUES (?,?)",
                           [("red", 7), ("blue", 7), ("green", 7), ("gray", 7), ("last", 1)])
        trim(path, cmd, reader)
        overlap(path, cmd, reader)
        guards(path, cmd, reader)
    with closing(sqlite3.connect(path)) as reopened:
        equal(reopened.execute("SELECT count(*) FROM intent").fetchone(), (6,))
        equal(reopened.execute("SELECT count(*) FROM receipt").fetchone(), (6,))
        equal(reopened.execute("PRAGMA foreign_key_check").fetchall(), [])


def mismatch(path, cmd):
    initialize_inbox(path)
    equal(cmd("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM"), "OK")
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.executemany("INSERT INTO stock VALUES (?,?)", [("red", 7), ("blue", 7), ("green", 7)])
        equal(accept(path, "first", "red", 2), "accepted")
        equal(resolve(path, "first"), "RESERVED")
        for sku in ("red", "blue", "green"):
            equal(accept(path, sku, sku, 1), "accepted")
        wake(cmd, "red")
        held = receive(cmd, "worker")
        # Simulate an incorrect historical import, without changing either stock balance.
        db.execute("UPDATE receipt SET sku='blue' WHERE event_id='first'")
        equal(held_skus(path), ["blue", "red"])
        equal(unresolved(path, 1), ["first"])
        equal(sweep(path, 1), [("green", "RESERVED")])
        equal(state(db, "green"), (6, [("green", 1, "RESERVED")]))
        rejected(RuntimeError, "reconcile", lambda: consume(cmd, path, "worker", held))
        equal(pending(cmd), 1)
        equal(state(db, "red"), (5, []))
        equal(state(db, "blue"), (7, [("first", 2, "RESERVED")]))
        equal(unresolved(path, 10), ["first", "red", "blue"])
        equal(sweep(path, 1), [])  # No eligible work does not mean the audit is clear.
        db.execute("UPDATE receipt SET sku='red', units=3 WHERE event_id='first'")
        equal(held_skus(path), ["red"])
        rejected(RuntimeError, "reconcile", lambda: resolve(path, "red"))
        equal(pending(cmd), 1)
        # Test repair only: first really debited red, as confirmed before fault injection.
        db.execute("UPDATE receipt SET sku='red', units=2 WHERE event_id='first'")
        equal(held_skus(path), [])
        equal(sweep(path, 1), [("red", "RESERVED")])
        equal(pending(cmd), 1)
        equal(consume(cmd, path, "worker", held), ("RESERVED", 1))
        equal(sweep(path, 1), [("blue", "RESERVED")])
        equal(unresolved(path, 10), [])
        equal(pending(cmd), 0)
        equal(state(db, "red"), (4, [("first", 2, "RESERVED"), ("red", 1, "RESERVED")]))
        equal(state(db, "blue"), (6, [("blue", 1, "RESERVED")]))
        equal(state(db, "green"), (6, [("green", 1, "RESERVED")]))
        db.execute("DELETE FROM intent WHERE event_id='first'")
        equal(unresolved(path, 10), [])
        equal(held_skus(path), ["red"])
        rejected(RuntimeError, "reconcile", lambda: resolve(path, "red"))
        print("PASS orphan: no open intents but red still held")
        print("PASS mismatch: green=6, held red/blue, pending=1; repaired red=4 blue=6 green=6 pending=0")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="valkey-trim-") as directory:
        root = Path(directory)
        run_case(root, sys.argv[1], sys.argv[2], exercise)
    equal(root.exists(), False)
    print(f"PASS SQLite {sqlite3.sqlite_version}: reopened 6 intents/6 receipts, removed test directory")
    with TemporaryDirectory(prefix="valkey-mismatch-") as directory:
        run_case(Path(directory), sys.argv[1], sys.argv[2], mismatch)
