"""Pin approved local Parquet bytes before validating any report."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class Member:
    part: str
    path: Path
    size: int
    digest: str


@contextmanager
def approved_files(members, private_parent, *, byte_budget):
    """Paths are from trusted local configuration, not arbitrary request input."""
    members = tuple(members)
    if (not members or len({m.part for m in members}) != len(members)
            or len({m.path for m in members}) != len(members)
            or any(type(m.size) is not int or m.size <= 0 for m in members)
            or sum(m.size for m in members) > byte_budget):
        raise ValueError("invalid manifest or staging budget")
    with TemporaryDirectory(prefix="freight-approved-", dir=private_parent) as temp:
        paths = []
        for n, member in enumerate(members):
            pinned = Path(temp) / f"{n}.parquet"
            digest = sha256()
            remaining = member.size
            with member.path.open("rb") as src, pinned.open("xb") as dst:
                while remaining:
                    block = src.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise ValueError(f"{member.part}: truncated member")
                    digest.update(block)
                    dst.write(block)
                    remaining -= len(block)
                if src.read(1) or digest.hexdigest() != member.digest:
                    raise ValueError(f"{member.part}: unapproved content")
            paths.append(str(pinned))
        yield paths


def checked_rows(db, paths, *, after_schema=lambda: None):
    for path in paths:
        columns = {col[0]: col[1] for col in db.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [path]).fetchall()}
        if columns.get("tracking") != "VARCHAR" or columns.get("fee_cents") != "BIGINT":
            raise ValueError("unexpected Parquet schema")
    after_schema()
    rows = db.execute("""
        SELECT tracking,fee_cents FROM read_parquet(?,union_by_name=true) ORDER BY tracking
    """, [paths]).fetchall()
    if any(not key or fee is None or fee < 0 for key, fee in rows):
        raise ValueError("invalid freight row")
    if len({row[0] for row in rows}) != len(rows):
        raise ValueError("duplicate tracking")
    return rows


def publish(db, members, private_parent, *, byte_budget,
            after_schema=lambda: None, before_commit=lambda: None):
    # One publisher per report; this example does not arbitrate report revisions.
    with approved_files(members, private_parent, byte_budget=byte_budget) as paths:
        rows = checked_rows(db, paths, after_schema=after_schema)
        db.execute("BEGIN")
        try:
            db.execute("DELETE FROM report_rows")
            if rows:
                db.executemany("INSERT INTO report_rows VALUES (?,?)", rows)
            before_commit()
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
