"""Read gross and refund-adjusted metrics in one DuckDB statement."""
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _sql(name):
    return (HERE / name).read_text(encoding="utf-8").strip().removesuffix(";")


# Only repository SQL is composed. All three business dates are bound parameters.
QUERY = f"""
WITH paid_windows AS ({_sql("rolling.sql")})
SELECT * FROM ({_sql("net-rolling.sql")}) AS report ORDER BY as_of
"""


def parameters(first, last, review_day):
    """Include both display endpoints. By default each row uses its own day-end."""
    if type(first) is not date or type(last) is not date or first > last:
        raise ValueError("expected ordered display dates")
    if review_day is not None and (type(review_day) is not date or review_day < last):
        raise ValueError("review day must cover the final display date")
    return [first, last, review_day]


def report(db, first, last, review_day=None):
    return db.execute(QUERY, parameters(first, last, review_day)).fetchall()
