from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

HEADER = "tracking,units,warehouse\n"
FAULTY = HEADER + "000042,3,E\n000043,x,E\n42,2,W\n000099,-2,E\n"
FIXED = HEADER + "000042,3,E\n000043,4,E\n42,2,W\n000099,2,E\n"
EXPECTED = (4, 11)


def inspect(path):
    with duckdb.connect() as db:
        db.execute("""CREATE TEMP TABLE staged AS
          SELECT * FROM read_csv(?, header=true, auto_detect=false,
            delim=',', columns={'tracking':'VARCHAR','units':'INTEGER','warehouse':'VARCHAR'},
            store_rejects=true)""", [str(path)])
        rejects = db.execute("""SELECT count(*) FROM (
            SELECT DISTINCT scan_id,file_id,line FROM reject_errors
        )""").fetchone()[0]
        bad = db.execute("""SELECT count(*) FROM staged WHERE units IS NULL OR units <= 0
                       OR tracking IS NULL OR NOT regexp_full_match(tracking, '[0-9]+')""").fetchone()[0]
        keys = db.execute("SELECT tracking FROM staged ORDER BY tracking").fetchall()
        count, units = db.execute("SELECT count(*), sum(units) FROM staged").fetchone()
        return rejects, bad, count, units, keys


def totals_only(path, previous):
    """Parser and totals control only. This cannot verify individual shipments."""
    rejects, bad, count, units, keys = inspect(path)
    if rejects or bad or (count, units) != EXPECTED or len(set(keys)) != count:
        return previous, (rejects, bad, count, units)
    return (count, units), (rejects, bad, count, units)


def equal(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


if __name__ == "__main__":
    with TemporaryDirectory(prefix="shipment-csv-rejects-") as tmp:
        path = Path(tmp) / "shipment.csv"
        old = (1, 1)
        path.write_text(FAULTY, encoding="utf-8")
        with duckdb.connect() as strict:
            try:
                strict.execute("""SELECT * FROM read_csv(?, header=true, auto_detect=false,
                    delim=',',columns={'tracking':'VARCHAR','units':'INTEGER','warehouse':'VARCHAR'})""",
                    [str(path)]).fetchall()
            except duckdb.ConversionException:
                pass
            else:
                raise AssertionError("strict parse unexpectedly succeeded")

        equal(totals_only(path, old), (old, (1, 1, 3, 3)))
        path.write_text(FIXED, encoding="utf-8")
        equal(totals_only(path, old), (EXPECTED, (0, 0, 4, 11)))
        equal(inspect(path)[-1], [("000042",), ("000043",), ("000099",), ("42",)])
        path.write_text(FIXED.rsplit("\n", 2)[0] + "\n", encoding="utf-8")
        equal(totals_only(path, old), (old, (0, 0, 3, 9)))
        print(f"duckdb={duckdb.__version__} parser_rejected=1 business_rejected=1 parsed=3 kept=(1,1)")
        print("corrected=(4,11) clean_but_missing=(3,9) kept_previous=YES")
