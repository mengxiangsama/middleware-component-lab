"""Kill only the child that has signalled its exact SQLite commit boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import multiprocessing
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from time import monotonic, sleep

from reservation import ACK, GROUP, STREAM, handle, initialize, ticket
from verify import run_case


def send(cmd, event, sku="red", units=2):
    return cmd("XADD", STREAM, "*", "sku", sku, "units", str(units), "event_id", event)


def read(cmd, owner):
    [(stream, [entry])] = cmd("XREADGROUP", "GROUP", GROUP, owner, "COUNT", "1", "STREAMS", STREAM, ">")
    assert stream == STREAM
    return ticket(cmd, owner, entry)


def pending(cmd):
    return cmd("XPENDING", STREAM, GROUP)[0]


def reclaim(cmd, original, owner):
    # The fixture has exactly one pending entry and no trimming. Wait for real idle time.
    assert pending(cmd) == 1
    cursor = "0-0"
    end = monotonic() + 4
    while monotonic() < end:
        cursor, entries, deleted = cmd("XAUTOCLAIM", STREAM, GROUP, owner, "120", cursor, "COUNT", "1")
        assert not deleted
        if entries:
            claimed = ticket(cmd, owner, entries[0])
            assert claimed.entry_id == original.entry_id and claimed.fields == original.fields
            assert claimed.deliveries == original.deliveries + 1
            return claimed
        sleep(.02)
    raise AssertionError("pending entry not reclaimed")


def worker(cmd, path, boundary, channel):
    item = read(cmd, "A-" + boundary)

    def park():
        channel.send(item)
        if not channel.poll(15):
            raise TimeoutError("parent did not stop worker")
        raise AssertionError("unexpected resume")

    handle(cmd, path, item, **{boundary: park})


def kill_at(cmd, path, boundary):
    def check_pending(item):
        if pending(cmd) != 1:
            raise AssertionError("expected one pending delivery")

    return kill_parked(worker, (cmd, path, boundary), boundary, check_pending)


def kill_parked(target, args, boundary, check):
    """Only target the spawned worker. Check the reported boundary while it is paused."""
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    with parent, child:
        process = ctx.Process(target=target, args=(*args, child))
        process.start()
        child.close()
        try:
            if not parent.poll(10):
                raise AssertionError("worker did not reach commit boundary")
            item = parent.recv()
            if not process.is_alive():
                raise AssertionError("worker already exited")
            check(item)
        finally:
            if process.is_alive():
                process.kill()
            process.join(5)
        if process.exitcode != -signal.SIGKILL:
            raise AssertionError(process.exitcode)
        print(f"worker {boundary} pid={process.pid} exit={process.exitcode}")
        process.close()
        return item


def state(reader, sku):
    units, = reader.execute("SELECT units FROM stock WHERE sku=?", (sku,)).fetchone()
    receipts = reader.execute("SELECT event_id, units, result FROM receipt WHERE sku=? ORDER BY event_id",
                              (sku,)).fetchall()
    return units, receipts


def crashes(cmd, path, reader):
    for boundary, sku, event in [("before_commit", "red", "r1"), ("after_commit", "blue", "r2")]:
        entry = send(cmd, event, sku)
        original = kill_at(cmd, path, boundary)
        assert original.entry_id == entry and original.deliveries == 1
        final = (5, [(event, 2, "RESERVED")])
        expected = (7, []) if boundary == "before_commit" else final
        assert state(reader, sku) == expected
        claimed = reclaim(cmd, original, "B-" + boundary)
        assert handle(cmd, path, claimed) == ("RESERVED", 1)
        assert pending(cmd) == 0 and state(reader, sku) == final
        print(f"PASS SIGKILL {boundary}: stock 7 -> {expected[0]} -> 5, receipts "
              f"{len(expected[1])} -> 1, deliveries=2, pending=0")


def replay_and_conflict(cmd, path, reader):
    first = send(cmd, "r1")
    assert handle(cmd, path, read(cmd, "retry")) == ("RESERVED", 1)
    # Failing to persist the conflict must not acknowledge the changed request.
    reader.execute("""CREATE TRIGGER block_review BEFORE INSERT ON conflict
                      BEGIN SELECT RAISE(ABORT,'review unavailable'); END""")
    send(cmd, "r1", "red", 3)
    changed = read(cmd, "review-old")
    try:
        handle(cmd, path, changed)
    except sqlite3.IntegrityError as exc:
        assert str(exc) == "review unavailable"
    else:
        raise AssertionError("review failure did not interrupt confirmation")
    assert pending(cmd) == 1 and not reader.execute("SELECT 1 FROM conflict").fetchall()
    reader.execute("DROP TRIGGER block_review")
    assert handle(cmd, path, reclaim(cmd, changed, "review-new")) == ("CONFLICT", 1)
    print("PASS review insert failed: pending=1; after repair conflict persisted and acknowledged")

    # Same business number, different stream IDs. A changed payload must leave audit evidence.
    for sku, units in [("blue", 2), ("red", 3)]:
        assert send(cmd, "r1", sku, units) != first
        assert handle(cmd, path, read(cmd, "review")) == ("CONFLICT", 1)
    assert reader.execute("SELECT * FROM conflict ORDER BY offered_sku").fetchall() == [
        ("r1", "blue", 2), ("r1", "red", 3)]
    assert state(reader, "red") == (5, [("r1", 2, "RESERVED")])
    assert state(reader, "blue") == (5, [("r2", 2, "RESERVED")])
    assert pending(cmd) == 0
    print("PASS same request re-sent; changed quantity or SKU isolated, 2 conflicts, stocks=5/5")
    send(cmd, "r3", "blue", 6)
    assert handle(cmd, path, read(cmd, "shortage")) == ("SHORT", 1)
    assert state(reader, "blue") == (5, [("r2", 2, "RESERVED"), ("r3", 6, "SHORT")])
    print("PASS 6 requested from 5: SHORT, stock=5")


def compete(cmd, path, reader):
    items = []
    for event in ("last-a", "last-b"):
        send(cmd, event, "last", 1)
        items.append(read(cmd, event))
    start = Barrier(2, timeout=4)

    def consume(item):
        start.wait()
        return handle(cmd, path, item)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(consume, items)) == [("RESERVED", 1), ("SHORT", 1)]
    units, rows = state(reader, "last")
    assert units == 0 and len(rows) == 2 and {r[2] for r in rows} == {"RESERVED", "SHORT"}
    loser, = [r[0] for r in rows if r[2] == "SHORT"]
    reader.execute("UPDATE stock SET units=8 WHERE sku='last'")
    send(cmd, loser, "last", 1)
    assert handle(cmd, path, read(cmd, "restocked")) == ("SHORT", 1)
    assert state(reader, "last") == (8, rows)
    print("PASS last unit race: RESERVED=1 SHORT=1 stock=0; restock 8, original refusal replayed")


def lock_and_ack(cmd, path, reader):
    send(cmd, "busy", "green", 2)
    slow = read(cmd, "slow")
    taken = []

    def while_writing():
        # The replacement owns the stream entry but cannot write through an uncommitted reservation.
        current = reclaim(cmd, slow, "fast")
        taken.append(current)
        try:
            handle(cmd, path, current)
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
        else:
            raise AssertionError("expected writer contention")
        assert pending(cmd) == 1 and state(reader, "green") == (7, [])

    result = handle(cmd, path, slow, before_commit=while_writing)
    assert state(reader, "green") == (5, [("busy", 2, "RESERVED")])
    assert result == ("RESERVED", 0) and pending(cmd) == 1
    current, = taken
    assert cmd("EVAL", ACK, "1", STREAM, GROUP, slow.entry_id, slow.owner, str(current.deliveries)) == 0
    assert cmd("EVAL", ACK, "1", STREAM, GROUP, slow.entry_id, current.owner, str(slow.deliveries)) == 0
    assert handle(cmd, path, current) == ("RESERVED", 1)
    assert state(reader, "green") == (5, [("busy", 2, "RESERVED")])
    assert pending(cmd) == 0
    print("PASS takeover before commit: SQLITE_BUSY unacked; late ACK=0, wrong owner/count=0, new owner ACK=1 stock=5")


def invalid(cmd, path, reader):
    send(cmd, "unlisted", "missing", 1)
    item = read(cmd, "catalog")
    try:
        handle(cmd, path, item)
    except LookupError as exc:
        assert str(exc) == "unknown SKU"
    else:
        raise AssertionError("missing SKU is not a stock refusal")
    assert pending(cmd) == 1 and not reader.execute("SELECT 1 FROM receipt WHERE event_id='unlisted'").fetchall()
    reader.execute("INSERT INTO stock VALUES ('missing', 2)")
    assert handle(cmd, path, reclaim(cmd, item, "catalog-fixed")) == ("RESERVED", 1)
    assert state(reader, "missing") == (1, [("unlisted", 1, "RESERVED")])

    for fields in [
        ("event_id", "bad", "sku", "red", "units", "-1"),
        ("event_id", "bad", "sku", "red", "units", "2", "units", "3"),
    ]:
        cmd("XADD", STREAM, "*", *fields)
        try:
            handle(cmd, path, read(cmd, "invalid"))
        except ValueError:
            pass
        else:
            raise AssertionError("bad fields accepted")
    assert pending(cmd) == 2 and state(reader, "red") == (5, [("r1", 2, "RESERVED")])
    assert not reader.execute("SELECT 1 FROM receipt WHERE event_id='bad'").fetchall()
    print("PASS unknown SKU retried after repair; negative units and duplicate field pending=2, no debit")


def exercise(path, cmd):
    initialize(path)
    assert cmd("XGROUP", "CREATE", STREAM, GROUP, "0-0", "MKSTREAM") == "OK"
    with closing(sqlite3.connect(path, isolation_level=None)) as reader:
        reader.executescript("INSERT INTO stock VALUES ('red',7), ('blue',7), ('green',7), ('last',1);")
        crashes(cmd, path, reader)
        replay_and_conflict(cmd, path, reader)
        compete(cmd, path, reader)
        lock_and_ack(cmd, path, reader)
        invalid(cmd, path, reader)


if __name__ == "__main__":
    if len(sys.argv) != 3 or not __debug__:
        raise SystemExit("usage: python3 -B verify_recovery.py /path/to/valkey-server /path/to/valkey-cli")
    with TemporaryDirectory(prefix="valkey-reserve-") as directory:
        root = Path(directory)
        run_case(root, sys.argv[1], sys.argv[2], exercise)
    assert not root.exists()
    print(f"PASS SQLite {sqlite3.sqlite_version}, test directory removed")
