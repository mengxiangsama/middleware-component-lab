"""Independent close records vs. a frozen delivery. No network or production data."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from chdb.session import Session

from rebuild import daily, init, period, publish, query, seal, table_id
from verify_rebuild import (CORRECTED, DAYS, FIRST, MOVED, OTHER, add, crash, refused,
                            session_path)


WINDOW = date(2026, 12, 16), date(2026, 12, 21)  # Beijing, stop excluded
SHANGHAI = ZoneInfo("Asia/Shanghai")
T0 = datetime(2026, 12, 17, 15, 59, 59, tzinfo=timezone.utc)
T1 = T0 + timedelta(seconds=1)

# Producer fixtures are independent of pay.history and the SQL delivery strings.
INITIAL = [(1, 101, 1, T0, "app", 7, 1200, 1), (2, 101, 1, T1, "web", 7, 1900, 1)]
REVISED = INITIAL + [(1, 101, 2, T0, "app", 42, 1200, 1)]
TRANSFER = REVISED + [(1, 101, 3, T1, "web", 42, 1500, 1)]
CLOSED = TRANSFER + [(1, 101, 4, T1, "web", 42, 1500, 0), (2, 101, 2, T1, "web", 7, 1900, 0)]
CANCEL_A = "(1,101,4,'2026-12-17 16:00:00','web',42,1500,0)"
CANCEL_B = "(2,101,2,'2026-12-17 16:00:00','web',7,1900,0)"


def upstream(batch, ledger):
    """Example producer. Never derive this list or calendar from the delivered table."""
    start, stop = WINDOW
    days = {start + timedelta(days=i): set() for i in range((stop - start).days)}
    for merchant, payment, revision, instant, channel, buyer, amount, included in ledger:
        fields = (merchant, payment, revision, int(instant.timestamp()),
                  channel.encode().hex().upper(), buyer, amount, included)
        days[instant.astimezone(SHANGHAI).date()].add(":".join(map(str, fields)))
    return {"batch": batch, "days": [
        {"day": day.isoformat(), "closed": True, "rows": len(rows),
         "sha256": sha256("\n".join(sorted(rows)).encode()).hexdigest()}
        for day, rows in days.items()
    ]}


def deliver(db, batch, *rows):
    db.query("TRUNCATE TABLE pay.history")
    if rows:
        add(db, *rows)
    seal(db, batch)


def deny(db, batch, manifest, reason):
    plans = query(db, "SELECT count() FROM pay.plans")
    with refused(db, reason):
        publish(db, batch, manifest=manifest)
    assert query(db, "SELECT count() FROM pay.plans") == plans


def baseline():
    # Control: both the builder and its audit see the same partial delivery.
    with TemporaryDirectory(prefix="payment-control-") as root:
        with closing(Session(session_path(root))) as db:
            init(db, window=None)
            deliver(db, 1, FIRST, OTHER)
            assert publish(db, 1) == "published" and daily(db) == DAYS
            deliver(db, 2, FIRST)
            deny(db, 2, upstream(2, INITIAL), "calendar not configured")
            assert publish(db, 2) == "published" and period(db) == "1\t1200\t1"
    print("PASS control without close records: lost Dec 18 accepted, 3100 -> 1200 cents")


def coverage(db):
    init(db, window=WINDOW)
    deliver(db, 1, OTHER, FIRST, FIRST)
    assert publish(db, 1, manifest=upstream(1, INITIAL)) == "published"
    assert daily(db) == DAYS and period(db) == "2\t3100\t1"
    print("PASS explicit zero days + replay + Beijing midnight: 2/3100/1")

    deliver(db, 9, FIRST, OTHER)
    no_zero = upstream(9, INITIAL)
    no_zero["days"].pop(3)
    deny(db, 9, no_zero, "calendar differs")
    bogus = upstream(9, INITIAL)
    bogus["days"][2]["rows"] = 0
    deny(db, 9, bogus, "history differs on 2026-12-18")
    deliver(db, 10, FIRST)
    deny(db, 10, upstream(10, INITIAL), "history differs on 2026-12-18")
    for position in (0, 2, -1):
        partial = upstream(10, INITIAL)
        partial["days"].pop(position)
        deny(db, 10, partial, "calendar differs")
    duplicate = upstream(10, INITIAL)
    duplicate["days"][3] = duplicate["days"][4]
    deny(db, 10, duplicate, "calendar differs")
    pending = upstream(10, INITIAL)
    pending["days"][3]["closed"] = False
    deny(db, 10, pending, "invalid close records")
    deny(db, 10, None, "missing or malformed manifest")
    deny(db, 10, upstream(1, INITIAL), "wrong manifest batch")
    print("PASS missing day, shortened calendar, duplicate, unclosed zero, missing or stale manifest blocked")

    deliver(db, 11, FIRST, OTHER.replace("(2,101,", "(2,202,"))
    deny(db, 11, upstream(11, INITIAL), "history differs on 2026-12-18")
    deliver(db, 12, FIRST, OTHER.replace("'web',7,", "'web',99,"))
    deny(db, 12, upstream(12, INITIAL), "history differs on 2026-12-18")
    deliver(db, 13, FIRST, OTHER, CORRECTED, MOVED, CANCEL_A)
    deny(db, 13, upstream(13, CLOSED), "history differs on 2026-12-18")
    deliver(db, 14, OTHER, CORRECTED, MOVED)
    deny(db, 14, upstream(14, TRANSFER), "history differs on 2026-12-17")
    deliver(db, 15, FIRST, OTHER, "(1,102,1,'2026-12-20 16:00:00','app',7,100,1)")
    deny(db, 15, upstream(15, INITIAL), "history outside calendar")
    deliver(db, 16, FIRST, OTHER, FIRST.replace("'app'", "'other'"))
    deny(db, 16, upstream(16, INITIAL), "invalid or conflicting revision")
    assert daily(db) == DAYS and query(db, "SELECT max(batch) FROM pay.plans") == "1"
    print("PASS wrong payment or buyer, missing withdrawal or old revision, out-of-range row: kept 2/3100/1")

    deliver(db, 2, FIRST, OTHER, CORRECTED)
    return table_id(db, "live")


def recovery(path, previous):
    manifest = upstream(2, REVISED)
    crash(path, "planned", 81, manifest=manifest)
    with closing(Session(path)) as db:
        assert table_id(db, "live") == previous
        plan = query(db, "SELECT candidate FROM pay.plans WHERE batch=2")
        assert plan and plan != previous
        deny(db, 2, None, "missing or malformed manifest")
        deny(db, 2, upstream(2, INITIAL), "manifest changed")
        # Deliberately break the immutable-table contract. Remove only a superseded
        # revision: the latest rows and the old report audit alone cannot detect it.
        frozen = table_id(db, "input_2")
        db.query("TRUNCATE TABLE pay.input_2")
        db.query("INSERT INTO pay.input_2 SELECT * FROM pay.history WHERE merchant_id=2 OR revision=2")
        assert table_id(db, "input_2") == frozen
        deny(db, 2, upstream(2, REVISED[1:]), "manifest changed")
        deny(db, 2, manifest, "history differs on 2026-12-17")
        db.query("INSERT INTO pay.input_2 VALUES " + FIRST)  # restore exact fixture for recovery
    crash(path, "exchanged", 82, manifest=manifest)
    with closing(Session(path)) as db:
        assert table_id(db, "live") == plan
        deny(db, 2, upstream(2, INITIAL), "manifest changed")
        assert publish(db, 2, manifest=manifest) == "active"
        assert table_id(db, "live") == plan and daily(db) == DAYS and period(db) == "2\t3100\t2"
        assert query(db, "SELECT count() FROM pay.plans WHERE batch=2") == "1"
    print("PASS exits 81/82: changed proof or same-UUID input blocked, restored proof exchanged once, 2/3100/2")


def finish(db):
    deliver(db, 3, FIRST, OTHER, CORRECTED, MOVED, MOVED)
    assert publish(db, 3, manifest=upstream(3, TRANSFER)) == "published"
    assert daily(db) == "2026-12-18\tweb\t2\t3400\t2"
    deliver(db, 4)
    deny(db, 4, upstream(4, []), "missing history")
    deliver(db, 5, FIRST, OTHER, CORRECTED, MOVED, CANCEL_A, CANCEL_B)
    assert publish(db, 5, manifest=upstream(5, CLOSED)) == "published"
    assert daily(db) == "" and period(db) == "0\t0\t0"
    print("PASS corrected day 2/3400/2, empty source blocked, full withdrawal history 0/0/0")

    # Reordered input, UTF-8, a separator inside the channel and multiple revisions on one day.
    extra = (1, 111, 1, T0, "移动:端", 42, 900, 1)
    delivered = "(1,111,1,'2026-12-17 15:59:59','移动:端',42,900,1)"
    deliver(db, 6, delivered, MOVED, OTHER, FIRST, CORRECTED, CANCEL_B, CANCEL_A, delivered)
    assert publish(db, 6, manifest=upstream(6, CLOSED + [extra])) == "published"
    assert daily(db) == "2026-12-17\t移动:端\t1\t900\t1"
    print("PASS reordered delivery + repeated UTF-8 channel containing colon: 1/900/1")

    deliver(db, 7, FIRST, OTHER, CORRECTED, MOVED, CANCEL_A, CANCEL_B, delivered,
            "(1,111,2,'2026-12-17 15:59:59','移动:端',42,900,0)")
    closed_extra = CLOSED + [extra, (1, 111, 2, T0, "移动:端", 42, 900, 0)]
    proof = upstream(7, closed_extra)

    def replace_proof(stage):
        if stage == "planned":
            proof["days"][1]["rows"] += 1

    with refused(db, "manifest changed"):
        publish(db, 7, manifest=proof, checkpoint=replace_proof)
    assert period(db) == "1\t900\t1"
    assert publish(db, 7, manifest=upstream(7, closed_extra)) == "published"
    assert daily(db) == "" and period(db) == "0\t0\t0"
    print("PASS proof replaced after plan: 900 retained, original proof resumed to 0")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O to enable assertions")
    baseline()
    with TemporaryDirectory(prefix="payment-coverage-") as directory:
        location = session_path(directory)
        with closing(Session(location)) as session:
            first = coverage(session)
        recovery(location, first)
        with closing(Session(location)) as session:
            finish(session)
    assert not Path(directory).exists()
    print("PASS temporary coverage database removed")
