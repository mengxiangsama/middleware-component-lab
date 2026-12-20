"""Small approved account snapshots. All visit files in this database use local IDs."""
from datetime import date


def enable_accounts(db):
    """Enable once after schema.sql and publication.sql on a fresh, single-writer database."""
    db.execute("BEGIN")
    try:
        if db.execute("SELECT EXISTS (FROM receipt) OR EXISTS (FROM publication)").fetchone()[0]:
            raise ValueError("enable account mapping before visits or releases")
        db.execute("""
            CREATE TABLE account_snapshot (
                edition INTEGER PRIMARY KEY CHECK (edition > 0),
                map_id VARCHAR UNIQUE NOT NULL CHECK (length(trim(map_id)) > 0),
                received_on DATE NOT NULL,
                row_count BIGINT NOT NULL CHECK (row_count >= 0)
            );
            CREATE TABLE account_link (
                edition INTEGER REFERENCES account_snapshot,
                origin VARCHAR CHECK (origin IN ('app','web','mini')),
                local_id VARCHAR CHECK (length(trim(local_id)) > 0),
                member_id VARCHAR NOT NULL CHECK (length(trim(member_id)) > 0),
                PRIMARY KEY (edition, origin, local_id)
            )
        """)
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def bind_accounts(db, edition, map_id, links, *, received_on):
    """Bind an authoritative iterable of (origin, local_id, member_id) triples, not inferred matches."""
    if (type(edition) is not int or not 0 < edition < 2**31 or type(received_on) is not date
            or type(map_id) is not str or not map_id.strip()):
        raise ValueError("invalid mapping header")
    rows = {}
    for origin, local, member in links:
        if (origin not in ("app", "web", "mini") or
                not all(type(k) is str and k.strip() for k in (local, member))):
            raise ValueError("invalid account link")
        if (origin, local) in rows:
            raise ValueError("duplicate local account")
        rows[origin, local] = member

    db.execute("BEGIN")
    try:
        old = db.execute("""
            SELECT edition, map_id, row_count FROM account_snapshot
            WHERE edition=? OR map_id=?
        """, [edition, map_id]).fetchall()
        if old:
            saved = db.execute("SELECT origin, local_id, member_id FROM account_link WHERE edition=?",
                               [edition]).fetchall()
            if (old != [(edition, map_id, len(rows))]
                    or {(s, k): v for s, k, v in saved} != rows):
                raise ValueError("conflicting account snapshot")
            result = "REPLAY"
        else:
            db.execute("INSERT INTO account_snapshot VALUES (?,?,?,?)",
                       [edition, map_id, received_on, len(rows)])
            if rows:
                db.executemany("INSERT INTO account_link VALUES (?,?,?,?)",
                               [(edition, s, k, v) for (s, k), v in rows.items()])
            result = "BOUND"
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
    return result


def mapping_for(db, edition, cutoff):
    """None denotes the original database with canonical member IDs."""
    if not db.execute("""
        SELECT 1 FROM information_schema.tables WHERE table_catalog=current_database()
        AND table_schema='main' AND table_name='account_snapshot'
    """).fetchone():
        return None
    bound = db.execute("""
        SELECT map_id FROM account_snapshot
        WHERE edition=? AND received_on<=?
          AND row_count=(SELECT count(*) FROM account_link WHERE edition=?)
    """, [edition, cutoff, edition]).fetchone()
    if not bound:
        raise ValueError("account snapshot unavailable")
    return bound[0]


def insert_mapped(db):
    """Reject the entire file on any unknown account, including a NULL key."""
    if db.execute("""
        SELECT 1 FROM incoming ANTI JOIN account_link
        USING (edition, origin, local_id) LIMIT 1
    """).fetchone():
        raise ValueError("unmapped account")
    db.execute("""
        INSERT INTO visits BY NAME
        SELECT edition, visit_day, origin, member_id
        FROM incoming JOIN account_link USING (edition, origin, local_id)
    """)
