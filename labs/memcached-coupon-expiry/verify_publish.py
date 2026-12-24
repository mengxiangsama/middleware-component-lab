"""Exercise reviewed changes on a separate campaign and real cache keys."""
from contextlib import closing
import sqlite3

from campaign import RECEIPTS, claim, page, publish
from verify_campaign import SCHEMA, connect


def verify_publish(path, cache):
    with closing(connect(path)) as admin, closing(connect(path)) as other:
        admin.executescript(SCHEMA + RECEIPTS)
        assert admin.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        admin.execute("INSERT INTO campaign VALUES (9, 1, 1, unixepoch()+86400, 'offer-A')")
        deadline, = admin.execute("SELECT closes_at FROM campaign WHERE id=9").fetchone()
        stop = (9, "stop", 1, 0, deadline, "paused")
        edit = (9, "edit", 1, 1, deadline, "offer-B")
        assert page(other, cache, 9) == (1, "offer-A")

        # Merely incrementing a revision lets an old open draft undo a stop.
        admin.execute("BEGIN IMMEDIATE")
        admin.execute("UPDATE campaign SET revision=revision+1, enabled=0 WHERE id=9")
        admin.execute("UPDATE campaign SET revision=revision+1, enabled=1 WHERE id=9")
        assert admin.execute("SELECT revision,enabled FROM campaign WHERE id=9").fetchone() == (3, 1)
        admin.rollback()
        print("PASS unchecked increments reopened v3 (rolled back)")

        # Hold a shared lock so the stop can write but cannot commit.
        other.execute("BEGIN")
        assert other.execute("SELECT revision FROM campaign WHERE id=9").fetchone() == (1,)
        try:
            publish(admin, *stop)
        except sqlite3.OperationalError as exc:
            assert exc.sqlite_errorcode == sqlite3.SQLITE_BUSY
        else:
            raise AssertionError("expected blocked commit")
        other.rollback()
        assert not admin.in_transaction
        assert other.execute("SELECT count(*) FROM campaign_publication").fetchone() == (0,)
        assert page(other, cache, 9) == (1, "offer-A")
        print("PASS busy commit: v1, receipts=0")

        assert publish(admin, *stop) == ("published", 2)
        assert publish(other, *edit) == ("stale", None)
        assert cache.get("coupon:9:v1") == "offer-A" and page(other, cache, 9) is None
        assert claim(other, 9, 301, "try", 1) == ("closed", None)
        print("PASS stop v2: stale draft rejected, cached v1 hidden, claim closed")

    with closing(connect(path)) as fresh:
        assert publish(fresh, 9, "review", 2, 1, deadline, "offer-B") == ("published", 3)
        assert publish(fresh, *stop) == ("replay", 2)
        assert publish(fresh, *stop[:-1], "changed") == ("conflict", None)
        assert page(fresh, cache, 9) == (3, "offer-B")
        assert cache.get("coupon:9:v3") == "offer-B"
        assert claim(fresh, 9, 301, "old", 1) == ("stale", None)
        assert claim(fresh, 9, 301, "new", 3)[0] == "issued"
        assert fresh.execute("SELECT revision FROM coupon").fetchall() == [(3,)]
        assert fresh.execute("SELECT count(*) FROM campaign_publication").fetchone() == (2,)
        print("PASS reviewed v3: stop replay=v2, conflict rejected, receipts=2, coupons=[3]")
