"""Run with verify-server.sh --function-scope against the pinned server."""
import json
from pathlib import Path
import signal
import sys

from verify_server import main, terminate, verify_visit

SQL = Path(__file__).with_name("function-report.sql").read_text()


def exercise(db):
    db.query("""
        CREATE TABLE function_events (
            surface String, function_id UInt16, action_id UInt16,
            event_id String, happened_at DateTime64(6, 'UTC'), member_id Nullable(UInt64)
        ) ENGINE = MergeTree ORDER BY (happened_at, surface, event_id)
    """)
    db.query("""
        CREATE TABLE function_rules (
            surface String, function_id UInt16, action_id UInt16,
            metric_key String, display_name String
        ) ENGINE = Memory
    """)
    db.query("""
        INSERT INTO function_events VALUES
            ('general',803,0,'a','2026-12-05 16:00:00.000000',42),
            ('general',803,0,'a','2026-12-05 16:00:00.000000',42),
            ('community',907,2,'a','2026-12-06 01:00:00',42),
            ('community',907,2,'b','2026-12-06 01:00:00',0),
            ('community',907,2,'c','2026-12-06 01:00:00',NULL),
            ('community',907,1,'d','2026-12-06 01:00:00',42),
            ('general',701,0,'e','2026-12-06 01:00:00',42),
            ('community',701,0,'f','2026-12-06 01:00:00',42),
            ('other',907,2,'g','2026-12-06 01:00:00',43),
            ('community',907,3,'h','2026-12-06 01:00:00',44),
            ('general',803,0,'old','2026-12-05 15:59:59.999999',93),
            ('general',803,0,'end','2026-12-06 16:00:00.000000',94)
    """)
    db.query("""
        INSERT INTO function_rules VALUES
            ('general',803,0,'bag','背包'),
            ('general',803,0,'bag','背包'),
            ('community',907,2,'bag','背包'),
            ('community',907,1,'order','订单'),
            ('general',701,0,'miniapp_entry','访问'),
            ('community',701,0,'home','访问')
    """)

    def report(mode):
        params = dict(start_day="2026-12-06", end_day="2026-12-07", mode=mode)
        return [json.loads(line) for line in db.query(SQL, "JSONEachRow", params).splitlines()]

    def figures(row):
        return row["clicks"], row["anonymous_clicks"], row["login_uv"]

    wrong = db.query("""
        SELECT count() FROM function_events AS e
        ALL INNER JOIN function_rules AS r ON e.function_id = r.function_id
        WHERE e.surface = 'community' AND e.function_id = 907 AND e.action_id = 2
    """, "TSVRaw").strip()
    assert wrong == "6", wrong  # 3 real clicks × 2 rules with function_id 907
    print("join on function_id alone: 3 real clicks falsely become 6")

    separate = report("sort")
    assert len(separate) == 7 and {r["grain"] for r in separate} == {"raw"}, separate
    bag_rows = [r for r in separate if r["display_label"] == "背包"]
    assert [(r["surface_key"], figures(r)) for r in bag_rows] == [
        ("community", (3, 2, 1)), ("general", (1, 0, 1))
    ], bag_rows
    assert sum(r["login_uv"] for r in bag_rows) == 2
    merged = report("merge")
    assert len(merged) == 6
    canon = {r["metric_key"]: figures(r) for r in merged if r["grain"] == "canonical"}
    assert canon == {"bag": (4, 2, 1), "order": (1, 0, 1),
                     "miniapp_entry": (1, 0, 1), "home": (1, 0, 1)}, merged
    unknown = [r for r in merged if r["mapping"] == "unmapped"]
    assert [(r["surface_key"], r["function_key"], r["action_key"], figures(r)) for r in unknown] == [
        ("community", 907, 3, (1, 0, 1)), ("other", 907, 2, (1, 0, 1))
    ], unknown
    # No rows multiplied by the duplicate rule; no missing action silently disappears.
    assert sum(r["clicks"] for r in separate) == sum(r["clicks"] for r in merged) == 9
    print("sort bag: 3/2/1 and 1/0/1; merge bag: 4 clicks, 2 anonymous, 1 login UV")
    print("same label/code 701 remains home + miniapp_entry; 907/1 remains order; unknown=2")

    db.query("INSERT INTO function_rules VALUES ('community',907,2,'other_bag','背包')")
    conflict = report("merge")
    refused = [r for r in conflict if r["mapping"] == "conflict"]
    assert len(refused) == 1
    assert (refused[0]["surface_key"], refused[0]["action_key"], figures(refused[0])) == (
        "community", 2, (3, 2, 1)
    ), conflict
    assert [figures(r) for r in conflict if r["metric_key"] == "bag"] == [(1, 0, 1)]
    assert sum(r["clicks"] for r in conflict) == 9
    print("ambiguous rule: 3 clicks quarantined, known bag 1; total still 9")
    verify_visit(db)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), exercise=exercise)
