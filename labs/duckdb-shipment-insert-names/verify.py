import duckdb
import sys

db = duckdb.connect(":memory:")
db.execute("""
  CREATE TABLE ledger (
    tracking VARCHAR PRIMARY KEY, units BIGINT NOT NULL CHECK (units > 0),
    amount_cents BIGINT NOT NULL CHECK (amount_cents >= 0),
    source VARCHAR DEFAULT 'carrier'
  )
""")
db.execute("""
  CREATE TEMP VIEW incoming AS
  SELECT '000021' AS tracking, 1190 AS amount_cents, 2 AS units
  UNION ALL
  SELECT '000042', 500, 5
""")
def sums():
    return db.execute("SELECT sum(units), sum(amount_cents) FROM ledger").fetchone()

db.execute("BEGIN")
db.execute("INSERT INTO ledger(tracking,units,amount_cents) SELECT * FROM incoming")
assert sums() == (1690, 7)
db.execute("ROLLBACK")
assert db.execute("SELECT count(*) FROM ledger").fetchone() == (0,)
db.execute("INSERT INTO ledger BY NAME SELECT tracking, amount_cents, units FROM incoming")
assert sums() == (7, 1690)
assert db.execute("SELECT tracking,source FROM ledger ORDER BY tracking").fetchall() == [
    ("000021", "carrier"), ("000042", "carrier")
]
for statement, error in [
    ("INSERT INTO ledger BY NAME SELECT '000057' AS tracking, 7 AS pieces, 1 AS amount_cents",
     duckdb.BinderException),
    ("INSERT INTO ledger BY NAME SELECT '000057' AS tracking, 1 AS amount_cents",
     duckdb.ConstraintException),
]:
    try:
        db.execute(statement)
    except error:
        assert sums() == (7, 1690)
    else:
        raise AssertionError("invalid column contract accepted")
db.execute("BEGIN")
db.execute("""INSERT INTO ledger BY NAME
  SELECT 1 AS units, '000057' AS tracking, 300 AS amount_cents, NULL AS source""")
assert db.execute("SELECT source FROM ledger WHERE tracking='000057'").fetchone() == (None,)
db.execute("ROLLBACK")
assert sums() == (7, 1690)
db.close()
print(f"Python={sys.version.split()[0]} DuckDB={duckdb.__version__}")
print("by position units=1690 amount_cents=7; by name units=7 amount_cents=1690")
print("unknown and missing required columns rejected; default source vs explicit NULL verified")
