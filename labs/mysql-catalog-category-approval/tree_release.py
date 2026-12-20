"""Publish a fixed catalog before accepting previews. All tree edits use this entry."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from approval import query


AUDIT = Path(__file__).resolve().parent.parent / "sqlite-category-path-audit"
BRANCHES = {1: "mall", 2: "east", 3: "west", 4: "sports", 5: "general"}
LEAVES = {101: "cards", 102: "toy", 103: "beauty"}


def snapshot(rows):
    """Validate a full, trusted export locally before taking any MySQL locks."""
    nodes = {}
    for key, parent, name in rows:
        if type(key) is not int or key in nodes:
            raise ValueError("invalid or duplicate category ID")
        if key == 1:
            if parent is not None:
                raise ValueError("expected mall root")
        elif type(parent) is not int or parent not in BRANCHES:
            raise ValueError("unknown parent")
        if not isinstance(name, str) or not name.strip() or len(name) > 64 or "\x00" in name:
            raise ValueError("invalid name")
        nodes[key] = (key, parent, name)
    if nodes.keys() != BRANCHES.keys() | LEAVES.keys():
        raise ValueError("incomplete or unexpected catalog")

    with closing(sqlite3.connect(":memory:")) as local:
        local.execute((AUDIT / "staging.sql").read_text(encoding="utf-8"))
        local.executemany("INSERT INTO staging_category VALUES (?, ?, ?)", nodes.values())
        paths = local.execute((AUDIT / "audit.sql").read_text(encoding="utf-8"),
                              {"max_depth": 8}).fetchall()
    if len(paths) != len(nodes) or any(row[1] != "valid" for row in paths):
        raise ValueError("invalid category path")
    # Use the ID chain for comparisons. Two branches can display the same text.
    return {str(key): [nodes[key][1], nodes[key][2], ids, label]
            for key, _, label, _, ids in paths}


def publish(db, version, rows, *, before_commit=lambda: None):
    """Use a dedicated idle autocommit connection and an increasing source version."""
    if type(version) is not int or not 0 < version < 2**63:
        raise ValueError("invalid source version")
    current = snapshot(rows)
    body = json.dumps(current, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    db.begin()
    try:
        ((previous, raw),) = query(db, """
            SELECT version_no,snapshot_body FROM tree_head WHERE singleton=1 FOR UPDATE
        """)
        if version < previous:
            raise ValueError("older tree")
        if version == previous:
            if body != raw:
                raise ValueError("same version with different tree")
            db.rollback()
            return "REPLAY", ()

        old = json.loads(raw)
        rules = query(db, "SELECT code FROM category_rule ORDER BY code FOR UPDATE")
        if {code for code, in rules} != set(LEAVES.values()):
            raise ValueError("unexpected rule set")
        changed = []
        for key, code in LEAVES.items():
            parent, name, path_ids, _ = current[str(key)]
            # The first installation invalidates all unversioned paths.
            moved = not previous or old[str(key)][2] != path_ids
            if moved:
                changed.append(code)
            query(db, """
                UPDATE category_rule
                SET parent_code=%s, display_name=%s, rule_rev=rule_rev+%s
                WHERE code=%s
            """, (BRANCHES[parent], name, int(moved), code))
        query(db, "UPDATE tree_head SET version_no=%s,snapshot_body=%s WHERE singleton=1",
              (version, body))
        before_commit()
        db.commit()
        return "PUBLISHED", tuple(changed)
    except BaseException:
        db.rollback()
        raise
