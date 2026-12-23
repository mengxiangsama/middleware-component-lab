"""Check a WAL-mode payment database handoff before upgrading a copy."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
import sqlite3
from tempfile import TemporaryDirectory

from order_manifest import OrderMismatch, checked_upgrade
from verify import GUARDS, ORDER_GUARD, TABLES, queue
from verify_changes import refunded, seed, unpaid, view
from verify_manifest import MERCHANT, ROWS, fixture, guards, refused, upgrade
from verify_replace import connect, snapshot


def run(root):
    live = root / "live.db"
    main_only = root / "copied-main.db"
    candidate = root / "snapshot.db"
    export = root / "approved.jsonl"
    # The independent synthetic cutoff includes the newly paid order and the
    # late order, but not the writer's uncommitted draft below.
    expected = [row if row[0] != "one" else [*row[:4], "PAID", 3] for row in ROWS]
    expected.append(["late", "tx-late", "CNY", 1990, "PENDING", 3])
    approval = fixture(export, expected)
    with closing(connect(live)) as writer, closing(connect(live)) as source:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.executescript(TABLES + ORDER_GUARD + ";")
        seed(writer, {"one": False, "other": False, "full": True, "001": False, "1": False})
        assert queue(live, unpaid("one")) == "CHECK_UNPAID_CLOSE"
        assert queue(live, refunded("full")) == "CHECK_FULL_REFUND"
        assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)

        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE orders SET state='PAID' WHERE id='one'")
        seed(writer, {"late": False})
        writer.commit()
        assert view(source, "one") == ("PAID", "CONFLICT", 3)
        assert view(source, "late") == ("PENDING", None, 3)
        assert Path(f"{live}-wal").stat().st_size > 0

        # Negative control ONLY, with writer still open and checkpoint fixed.
        copyfile(live, main_only)
        with closing(connect(main_only)) as wrong:
            assert wrong.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert view(wrong, "one") == ("PENDING", "CHECK_UNPAID_CLOSE", 3)
            assert view(wrong, "late") is None
            before = snapshot(wrong), guards(wrong)
            error = refused(OrderMismatch, lambda: upgrade(wrong, export, approval))
            assert error.examples == {"changed": ["one"], "missing": ["late"]}, error.examples
            assert (snapshot(wrong), guards(wrong)) == before
            # Even an intact earlier approved export is not this cutover's cutoff.
            earlier = root / "earlier.jsonl"
            old_approval = fixture(earlier, ROWS, ["orders-v1", MERCHANT, "batch-41"])
            old_approval = replace(old_approval, cutoff="batch-41")
            refused(ValueError, lambda: upgrade(wrong, earlier, old_approval), "wrong scope")
            # Wrong plan control: both old inputs agree, but a later payment is lost.
            assert checked_upgrade(wrong, earlier, old_approval, merchant=MERCHANT,
                                   cutoff="batch-41") == 2
            assert view(wrong, "one") == ("PENDING", "CONFLICT", 3)
            assert view(wrong, "late") is None
            print("older export rejected for current plan; older plan passes but misses later payment")
        print("main-only integrity=ok; old unpaid classification; cutoff refuses changed=one missing=late")

        writer.execute("BEGIN IMMEDIATE")
        seed(writer, {"uncommitted": False})
        try:
            assert view(writer, "uncommitted") is not None
            assert view(source, "uncommitted") is None
            with closing(connect(candidate)) as dest:
                # Backup uses a separate source connection with no write transaction.
                source.backup(dest)
        finally:
            writer.rollback()
        original = snapshot(source), guards(source)

        with closing(connect(candidate)) as dest:
            assert dest.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert view(dest, "one") == ("PAID", "CONFLICT", 3)
            assert view(dest, "late") == ("PENDING", None, 3)
            assert view(dest, "uncommitted") is None
            assert upgrade(dest, export, approval) == 1
            assert guards(dest) == GUARDS
            assert view(dest, "full") == ("PAID", "CONFLICT", 0)
            assert upgrade(dest, export, approval) == 0
        assert (snapshot(source), guards(source)) == original
        assert view(source, "full") == ("PAID", "CHECK_FULL_REFUND", 0)
        print("online backup preserved committed WAL; excluded uncommitted draft; candidate upgrade=1 retry=0")
        print("source remains unchanged; no payment, refund or inventory action")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O.")
    with TemporaryDirectory(prefix="order-wal-handoff-") as tmp:
        run(Path(tmp))
    print(f"PASS SQLite {sqlite3.sqlite_version} payment WAL handoff")
