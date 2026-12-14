"""Gate a small, single-writer dashboard refresh on immutable full input batches."""
from pathlib import Path
from uuid import uuid4

from verify import rows
from verify_revision import AFTER, ARGS, KEYS, REPORT, exercise as check_revisions


CONFLICTS = Path(__file__).with_name("revision-conflicts.sql").read_text()
RECOVERED = [("DAY", "2026-12-08", 2, 1, 1),
             ("DAY", "2026-12-09", 2, 0, 1),
             ("PERIOD", None, 4, 1, 2)]


def source(batch):
    if type(batch) is not int or not 0 < batch < 2**64:
        raise ValueError("expected a positive UInt64 batch")
    return f"visit_release.events_{batch}"


def seal(db, batch, *, repaired=False):
    # Only the fixture creator writes this table. Never add rows after this statement.
    origin = "visit_repaired" if repaired else "visit_revision"
    db.query(f"""CREATE TABLE {source(batch)} ENGINE=MergeTree
                 ORDER BY (event_id,revision) AS SELECT * FROM {origin}""")


def on_batch(statement, batch):
    marker = "FROM visit_revision\n"
    if statement.count(marker) != 1:
        raise ValueError("expected exactly one event history source")
    return statement.replace(marker, f"FROM {source(batch)}\n")


def conflicts(db, batch):
    return [(r["event_id"], r["revision"], r["variants"])
            for r in rows(db, on_batch(CONFLICTS, batch))]


def current(db):
    result = rows(db, """SELECT batch,grain,report_day,pv,guest_pv,login_uv
                         FROM visit_release.live ORDER BY grain, report_day""")
    return [(r["batch"], *(r[key] for key in KEYS)) for r in result]


def publish(db, batch):
    return publish_with(db, batch, build_candidate)


def publish_with(db, batch, prepare):
    # One writer, immutable batch IDs, one fixed report scope. Never retry a swap blindly.
    source(batch)
    active = int(db.query("SELECT max(batch) FROM visit_release.live"))
    if active >= batch:
        return ("already active" if active == batch else "stale"), []
    errors = conflicts(db, batch)
    if errors:
        return "blocked", errors
    candidate = prepare(db, batch)
    db.query(f"EXCHANGE TABLES visit_release.live AND {candidate}")
    return "published", []


def build_candidate(db, batch):
    # A previous attempt may have stopped before EXCHANGE. Never append to its table.
    source(batch)
    candidate = f"visit_release.ready_{batch}_{uuid4().hex}"
    db.query(f"CREATE TABLE {candidate} AS visit_release.live")
    db.query(f"""INSERT INTO {candidate}
                 SELECT toUInt64({batch}), * FROM ({on_batch(REPORT, batch)})""", params=ARGS)
    # Even an empty page must produce a period row. A missing report must not go live.
    count = db.query(f"SELECT countIf(grain='PERIOD' AND batch={batch}) FROM {candidate}")
    if int(count) != 1:
        raise RuntimeError("missing or duplicate period row")
    return candidate


def init_release(db):
    db.query("CREATE DATABASE visit_release ENGINE=Atomic")
    db.query("""CREATE TABLE visit_release.live (
        batch UInt64, grain String, report_day Nullable(Date),
        pv UInt64, guest_pv UInt64, login_uv UInt64
    ) ENGINE=MergeTree ORDER BY (batch, grain)""")


def exercise(db):
    check_revisions(db)
    init_release(db)
    # An identical retry, with guest 0 replacing NULL, must pass.
    db.query("""INSERT INTO visit_revision VALUES
                (102,1,'2026-12-08 04:00:00.000','home',0,1)""")
    seal(db, 1)
    assert conflicts(db, 1) == []
    # After sealing: page, identity, timestamp, validity, and a superseded revision.
    db.query("""INSERT INTO visit_revision VALUES
                (101,2,'2026-12-08 16:00:00.000','orders',7,1),
                (102,1,'2026-12-08 04:00:00.000','home',42,1),
                (103,1,'2026-12-10 04:00:00.000','home',7,1),
                (104,2,'2026-12-08 04:01:00.000','home',8,1),
                (105,1,'2026-12-09 04:01:00.000','home',77,1),
                (106,1,'2026-12-08 05:00:00.000','home',42,1)""")
    old = [(1, *row) for row in AFTER]
    assert publish(db, 1) == ("published", [])
    assert current(db) == old
    print("PASS batch 1: NULL/0 replay accepted; sealed period PV/UV=3/1")

    seal(db, 2)
    expected = [(101,2,2), (102,1,2), (103,1,2), (104,2,2), (105,1,2)]
    # Filtering first hides conflicting pages, days and withdrawals.
    early = CONFLICTS.replace("GROUP BY event_id", """WHERE page='home' AND valid=1
        AND visited_at >= toDateTime64('2026-12-08',3,'Asia/Shanghai')
        AND visited_at < toDateTime64('2026-12-10',3,'Asia/Shanghai')
        GROUP BY event_id""")
    assert [r["event_id"] for r in rows(db, on_batch(early, 2))] == [102, 105]
    for _ in range(2):
        assert publish(db, 2) == ("blocked", expected)
        assert current(db) == old
    print("PASS batch 2: early filter found 2/5; blocked twice; active=1")

    # A newer revision does not repair two different payloads in the same old revision.
    db.query("""INSERT INTO visit_revision VALUES
                (102,2,'2026-12-08 04:02:00.000','home',NULL,1)""")
    seal(db, 3)
    assert publish(db, 3) == ("blocked", expected) and current(db) == old
    print("PASS batch 3: newer revision did not mask historical conflicts; active=1")

    # Separate authoritative reconstruction. Keep the bad source and snapshots for review.
    db.query("CREATE TABLE visit_repaired AS visit_revision")
    db.query("INSERT INTO visit_repaired SELECT * FROM visit_release.events_1")
    db.query("""INSERT INTO visit_repaired VALUES
                (102,2,'2026-12-08 04:02:00.000','home',NULL,1),
                (106,1,'2026-12-08 05:00:00.000','home',42,1)""")
    seal(db, 4, repaired=True)
    assert conflicts(db, 4) == []
    # Deliberately leave a complete candidate unexchanged, then retry the same input.
    abandoned = build_candidate(db, 4)
    assert current(db) == old
    assert publish(db, 4) == ("published", [])
    assert int(db.query(f"SELECT count() FROM {abandoned} WHERE batch=4")) == len(RECOVERED)
    print("PASS staged but not exchanged: active=1; fresh attempt published batch 4")
    fixed = [(4, *row) for row in RECOVERED]
    assert current(db) == fixed
    assert publish(db, 4) == ("already active", [])
    assert publish(db, 1) == ("stale", [])
    assert current(db) == fixed and conflicts(db, 2) == expected
    print("PASS batch 4: repaired period PV/UV=4/2; retry and stale batch kept active=4")
