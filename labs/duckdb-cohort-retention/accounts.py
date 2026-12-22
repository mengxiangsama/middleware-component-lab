"""Small approved account snapshots. All visit files in this database use local IDs."""
from datetime import date

from history import HISTORY_SCHEMA, validate_spans


def enable_accounts(db, *, timed=False):
    """Enable once after schema.sql and publication.sql on a fresh, single-writer database."""
    if type(timed) is not bool:
        raise ValueError("invalid account mode")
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
        """)
        db.execute(HISTORY_SCHEMA if timed else """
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


def account_table(db):
    """The database layout fixes the contract, never infer it from a delivery."""
    tables = {name for (name,) in db.execute("""
        SELECT table_name FROM information_schema.tables WHERE table_catalog=current_database()
        AND table_schema='main' AND table_name IN ('account_snapshot','account_link','account_span')
    """).fetchall()}
    if not tables:
        return None
    if tables == {"account_snapshot", "account_span"}:
        return "account_span"
    if tables == {"account_snapshot", "account_link"}:
        return "account_link"
    raise ValueError("inconsistent account schema")


def bind_accounts(db, edition, map_id, links, *, received_on):
    """Bind (origin, local_id, member_id), plus start_us and end_us in timed mode."""
    if (type(edition) is not int or not 0 < edition < 2**31 or type(received_on) is not date
            or type(map_id) is not str or not map_id.strip()):
        raise ValueError("invalid mapping header")
    table = account_table(db)
    if table is None:
        raise ValueError("account mapping disabled")
    timed = table == "account_span"
    rows, keys = [], set()
    for link in links:
        # Keep accepting rows from iterable exports, including generators.
        try:
            link = tuple(link)
        except TypeError as error:
            raise ValueError("invalid account link") from error
        if len(link) != (5 if timed else 3):
            raise ValueError("invalid account link")
        origin, local, member = link[:3]
        if (origin not in ("app", "web", "mini") or
                not all(type(k) is str and k.strip() for k in (local, member))):
            raise ValueError("invalid account link")
        if timed:
            start, end = link[3:]
            if type(start) is not int or type(end) is not int or not -(2**63) <= start < end < 2**63:
                raise ValueError("invalid account span")
        else:
            if (origin, local) in keys:
                raise ValueError("duplicate local account")
            keys.add((origin, local))
        rows.append(link)
    if timed:
        validate_spans(rows)

    db.execute("BEGIN")
    try:
        old = db.execute("""
            SELECT edition, map_id, row_count FROM account_snapshot
            WHERE edition=? OR map_id=?
        """, [edition, map_id]).fetchall()
        if old:
            saved = db.execute(f"SELECT * EXCLUDE (edition) FROM {table} WHERE edition=?",
                               [edition]).fetchall()
            if old != [(edition, map_id, len(rows))] or sorted(saved) != sorted(rows):
                raise ValueError("conflicting account snapshot")
            result = "REPLAY"
        else:
            db.execute("INSERT INTO account_snapshot VALUES (?,?,?,?)",
                       [edition, map_id, received_on, len(rows)])
            if rows:
                values = "?,?,?,?,?,?" if timed else "?,?,?,?"
                db.executemany(f"INSERT INTO {table} VALUES ({values})",
                               [(edition, *row) for row in rows])
            result = "BOUND"
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
    return result


def mapping_for(db, edition, cutoff):
    """None denotes the original database with canonical member IDs."""
    table = account_table(db)
    if table is None:
        return None
    bound = db.execute(f"""
        SELECT map_id FROM account_snapshot
        WHERE edition=? AND received_on<=?
          AND row_count=(SELECT count(*) FROM {table} WHERE edition=?)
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
