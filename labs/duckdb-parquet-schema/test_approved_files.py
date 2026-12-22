"""Use real Parquet files and replace an input after its schema has been checked."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
from approved_files import Member, checked_rows, publish


def check(got, expected):
    if got != expected:
        raise AssertionError((got, expected))


def pack(db, path, tracking, cents):
    # Synthetic constants and fixture-owned path, not caller-provided SQL.
    quoted = "'" + str(path).replace("'", "''") + "'"
    db.execute(f"COPY (SELECT '{tracking}' tracking, {cents}::BIGINT fee_cents) "
               f"TO {quoted} (FORMAT PARQUET)")


def approve(part, path):
    # Fixture stands in for an independent upstream sealed manifest.
    raw = path.read_bytes()
    return Member(part, path, len(raw), sha256(raw).hexdigest())


def report(db):
    return (db.execute("SELECT * FROM report_rows ORDER BY tracking").fetchall(),
            db.execute("SELECT SUM(fee_cents) FROM report_rows").fetchone()[0])


def rejects(action, kind, phrase):
    try:
        action()
    except kind as error:
        if phrase not in str(error):
            raise
    else:
        raise AssertionError(f"expected rejection: {phrase}")


def verify(root, db):
    inbox, scratch = root / "inbox", root / "scratch"
    inbox.mkdir()
    scratch.mkdir()
    east, west, wrong = (inbox / f"{name}.parquet" for name in ("east", "west", "new-west"))
    db.execute("CREATE TABLE report_rows(tracking VARCHAR PRIMARY KEY, fee_cents BIGINT NOT NULL)")
    db.execute("INSERT INTO report_rows VALUES ('0007', 1000), ('0008', 400)")
    original = ([("0007", 1000), ("0008", 400)], 1400)
    correct = ([("0007", 1200), ("0008", 900)], 2100)
    pack(db, east, "0007", 1200)
    pack(db, west, "0008", 900)
    pack(db, wrong, "0008", 1900)
    manifest = [approve("east", east), approve("west", west)]
    good_west, wrong_west = west.read_bytes(), wrong.read_bytes()
    check(len(wrong_west), len(good_west))
    budget = sum(m.size for m in manifest)

    def replace_west():
        if not wrong.exists():
            wrong.write_bytes(wrong_west)
        wrong.replace(west)

    # Baseline: both schema checks pass, counts/keys remain correct; a mutable path moves.
    mixed = checked_rows(db,[str(east),str(west)],after_schema=replace_west)
    check(mixed,[("0007",1200),("0008",1900)])
    check(sum(cents for _,cents in mixed),3100)
    rejects(lambda: publish(db,manifest,scratch,byte_budget=budget),ValueError,
            "west: unapproved content")
    check(report(db),original)
    check(list(scratch.iterdir()),[])
    print("mutable-path baseline read 3100 with the right schema and two rows; pre-stage replacement rejected")

    west.unlink()
    rejects(lambda: publish(db,manifest,scratch,byte_budget=budget),FileNotFoundError,
            "west.parquet")
    check(report(db),original)
    check(list(scratch.iterdir()),[])
    west.write_bytes(good_west[:len(good_west)//2])
    rejects(lambda: publish(db,manifest,scratch,byte_budget=budget),ValueError,
            "west: truncated member")
    check(report(db),original)
    check(list(scratch.iterdir()),[])
    west.write_bytes(good_west)
    rejects(lambda: publish(db,manifest,scratch,byte_budget=budget-1),ValueError,
            "staging budget")

    def fail_commit():
        raise RuntimeError("before report commit")

    rejects(lambda: publish(db,manifest,scratch,byte_budget=budget,before_commit=fail_commit),
            RuntimeError,"before report commit")
    check(report(db),original)
    check(list(scratch.iterdir()),[])
    publish(db,manifest,scratch,byte_budget=budget,after_schema=replace_west)
    check(report(db),correct)
    check(west.read_bytes(),wrong_west)
    check(list(scratch.iterdir()),[])
    print(f"DuckDB {duckdb.__version__}: truncated/over-budget/commit-failed kept 1400; "
          "swapped after check, pinned approved result still 2100")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="freight-file-replacement-") as temp:
        root = Path(temp)
        with closing(duckdb.connect(str(root/"report.duckdb"))) as db:
            verify(root, db)
