"""Import pre-parsed fee rows for one approved synthetic carrier account."""
import re

from pymysql.err import IntegrityError

INSERT = "INSERT INTO freight_line (statement_id, tracking_no, fee_cents) VALUES (%s,%s,%s)"
CODE = re.compile(r"[A-Za-z0-9-]{1,24}", re.ASCII)
CENTS = re.compile(r"[0-9]{1,10}", re.ASCII)


class ImportConflict(ValueError):
    pass


def field(value):
    if not isinstance(value, str) or not CODE.fullmatch(value):
        raise ValueError("invalid statement or tracking text")
    return value.encode("ascii")


def apply_bill(conn, statement, raw_rows):
    """Own one new transaction. Do not pass a connection with a live transaction."""
    statement_id = field(statement)
    prepared = {}
    for raw_tracking, raw_fee in raw_rows:
        tracking = field(raw_tracking)
        if not isinstance(raw_fee, str) or not CENTS.fullmatch(raw_fee) or int(raw_fee) > 4294967295:
            raise ValueError("fee cents not a supported exact nonnegative integer")
        if tracking in prepared:
            raise ImportConflict("duplicate tracking inside the submitted batch")
        prepared[tracking] = int(raw_fee)
    if not prepared:
        raise ValueError("empty batch")
    inserted = replayed = 0
    conn.begin()
    try:
        with conn.cursor() as cursor:
            for tracking, fee in sorted(prepared.items()):
                key = (statement_id, tracking)
                try:
                    cursor.execute(INSERT, (*key, fee))
                    inserted += 1
                except IntegrityError as exc:
                    if exc.args[0] != 1062:
                        raise
                    cursor.execute(
                        "SELECT fee_cents FROM freight_line "
                        "WHERE statement_id=%s AND tracking_no=%s FOR UPDATE", key
                    )
                    if cursor.fetchone() != (fee,):
                        raise ImportConflict("original line has different fee cents") from exc
                    replayed += 1
    except Exception:
        conn.rollback()
        raise
    conn.commit()  # A lost commit result is not a verified rollback.
    return inserted, replayed
