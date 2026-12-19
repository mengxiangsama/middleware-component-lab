"""Controlled interleavings against two real SQLite connections and Memcached."""

from contextlib import closing
import sqlite3
import time

from campaign import RefreshRequired, claim, page


SCHEMA = """
CREATE TABLE campaign(
    id INTEGER PRIMARY KEY,
    revision INTEGER NOT NULL CHECK(revision > 0),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    closes_at INTEGER NOT NULL,
    terms TEXT NOT NULL
) STRICT;
CREATE TRIGGER advance_revision BEFORE UPDATE ON campaign
WHEN NEW.id <> OLD.id OR NEW.revision <= OLD.revision
BEGIN
    SELECT RAISE(ABORT, 'advance revision');
END;
CREATE TABLE coupon(
    id INTEGER PRIMARY KEY,
    campaign INTEGER NOT NULL REFERENCES campaign(id),
    member INTEGER NOT NULL,
    request TEXT NOT NULL,
    revision INTEGER NOT NULL,
    UNIQUE(campaign, member)
) STRICT;
INSERT INTO campaign VALUES (7, 1, 1, unixepoch()+45*86400, 'save-10');
"""


def connect(path):
    options = {}
    if hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"):
        options["autocommit"] = sqlite3.LEGACY_TRANSACTION_CONTROL
    db = sqlite3.connect(path, timeout=0, isolation_level=None, **options)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def natural_expiry(reader, ops, cache):
    # The business deadline is independent of the cache server's clock.
    ops.execute("INSERT INTO campaign VALUES (8, 1, 1, unixepoch()+2, 'short')")
    assert page(reader, cache, 8) == (1, "short")
    changes = ops.total_changes
    limit = time.monotonic() + 5
    while True:
        revision, remaining = reader.execute(
            "SELECT revision, closes_at-unixepoch() FROM campaign WHERE id=8"
        ).fetchone()
        if remaining <= 0:
            break
        if time.monotonic() >= limit:
            raise TimeoutError("waiting for SQLite cutoff")
        time.sleep(0.05)
    assert revision == 1 and changes == ops.total_changes
    assert page(reader, cache, 8) is None
    assert claim(reader, 8, 101, "req-f", 1) == ("closed", None)
    print("PASS natural deadline: unchanged v1; page hidden; claim closed")


def verify_campaign(path, cache):
    with closing(connect(path)) as reader, closing(connect(path)) as ops:
        ops.executescript(SCHEMA)
        deadline, = ops.execute("SELECT closes_at FROM campaign").fetchone()
        old_key = "coupon:7:v1"
        assert page(reader, cache, 7) == (1, "save-10")
        assert cache.get(old_key) == "save-10"
        try:
            ops.execute("UPDATE campaign SET terms='different' WHERE id=7")
        except sqlite3.IntegrityError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_TRIGGER
        else:
            raise AssertionError("terms changed without advancing the revision")
        assert ops.execute("SELECT terms FROM campaign WHERE id=7").fetchone() == ("save-10",)
        print("PASS changed terms without revision bump rejected")
        issued = claim(reader, 7, 101, "req-a", 1)
        assert issued == ("issued", 1)

        # The slow read starts before a stop. Deleting an unversioned key
        # cannot prevent that read from writing after the stop commits.
        legacy = "coupon:7:current"
        cache.put(legacy, "save-10", deadline)
        cache.delete(old_key)
        paused = []

        class LateFill:
            def get(self, key):
                assert key == old_key and cache.get(key) is None
                return None

            def put(self, key, value, until):
                ops.execute("BEGIN IMMEDIATE")
                ops.execute("UPDATE campaign SET enabled=0, revision=2 WHERE id=7")
                try:
                    claim(reader, 7, 102, "req-b", 1)
                except sqlite3.OperationalError as exc:
                    assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
                    paused.append("busy")
                else:
                    raise AssertionError("claim escaped an active writer")
                ops.commit()
                cache.delete(legacy)
                assert cache.get(legacy) is None
                cache.put(legacy, value, until)
                cache.put(key, value, until)

        try:
            page(reader, LateFill(), 7)
        except RefreshRequired:
            pass
        else:
            raise AssertionError("a changed campaign was returned")
        assert paused == ["busy"]
        assert cache.get(legacy) == cache.get(old_key) == "save-10"
        assert page(reader, cache, 7) is None
        assert claim(reader, 7, 102, "req-b", 1) == ("closed", None)
        assert claim(reader, 7, 101, "req-a", 1) == ("replay", issued[1])
        assert reader.execute("SELECT count(*) FROM coupon").fetchone() == (1,)
        print("PASS stop: deleted legacy key refilled=save-10; v1 refresh required; "
              "busy -> closed; receipt 1 replayed; total=1")

        ops.execute("UPDATE campaign SET enabled=1, revision=3, terms='save-5' WHERE id=7")
        assert claim(reader, 7, 102, "req-b", 1) == ("stale", None)
        assert claim(reader, 7, 101, "req-a", 3) == ("conflict", None)
        assert page(reader, cache, 7) == (3, "save-5")
        assert cache.get(old_key) == "save-10"
        assert cache.get("coupon:7:v3") == "save-5"
        assert page(reader, cache, 7) == (3, "save-5")
        cache.delete("coupon:7:v3")
        assert page(reader, cache, 7) == (3, "save-5")
        assert cache.get("coupon:7:v3") == "save-5"

        # A cancelled stop must not revoke a valid page.
        ops.execute("BEGIN IMMEDIATE")
        ops.execute("UPDATE campaign SET enabled=0, revision=4 WHERE id=7")
        ops.rollback()
        assert claim(reader, 7, 102, "req-c", 3) == ("issued", 2)
        assert claim(reader, 7, 102, "req-d", 3) == ("already_claimed", None)
        print("PASS reopen: v1 stale; v3=save-5 after refill; changed request "
              "payload conflicts; stop rolled back; receipt 2 issued")

        # Keep a live cache key while shortening the business deadline.
        class ShortenDuringHit:
            def get(self, key):
                value = cache.get(key)
                assert value == "save-5"
                ops.execute("UPDATE campaign SET closes_at=unixepoch(), revision=4 WHERE id=7")
                return value

        try:
            page(reader, ShortenDuringHit(), 7)
        except RefreshRequired:
            pass
        else:
            raise AssertionError("a superseded cache hit was returned")
        print("PASS cutoff shortened during cache hit: refresh required")
        assert cache.get("coupon:7:v3") == "save-5"
        assert page(reader, cache, 7) is None
        assert claim(reader, 7, 103, "req-e", 3) == ("closed", None)
        assert claim(reader, 7, 103, "req-f", 4) == ("closed", None)

        natural_expiry(reader, ops, cache)

    with closing(connect(path)) as restored:
        assert claim(restored, 7, 102, "req-c", 3) == ("replay", 2)
        rows = restored.execute(
            "SELECT id,member,revision FROM coupon ORDER BY id"
        ).fetchall()
        assert rows == [(1, 101, 1), (2, 102, 3)]
        print(f"PASS SQLite {sqlite3.sqlite_version}: expired with live v3; "
              f"reopened database; receipts={rows}")
