"""Fixed cutoff over an append-only payout projection, not a transfer API."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date


def sql(conn, query, args=()):
    with conn.cursor() as cur:
        cur.execute(query, args)
        return cur.fetchall()


@contextmanager
def transaction(conn):
    conn.begin()
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def publish_locked(conn, account, day, ref, cents):
    """In caller's transaction. Every writer (including backfills) must use this."""
    ((previous,),) = sql(conn, "SELECT published_seq FROM export_account WHERE account_id=%s FOR UPDATE", (account,))
    existing = sql(conn, """SELECT published_seq,grant_day,amount_cent FROM export_grant
                            WHERE account_id=%s AND grant_ref=%s FOR UPDATE""", (account, ref))
    if existing:
        seq, old_day, old_cents = existing[0]
        if (day, cents) != (old_day, old_cents):
            raise ValueError("existing reference has different facts")
        return seq
    next_seq = previous + 1
    sql(conn, "INSERT INTO export_grant VALUES (%s,%s,%s,%s,%s)", (account, next_seq, day, ref, cents))
    sql(conn, "UPDATE export_account SET published_seq=%s WHERE account_id=%s", (next_seq, account))
    return next_seq


def publish(conn, account, day, ref, cents):
    with transaction(conn):
        return publish_locked(conn, account, day, ref, cents)


@dataclass(frozen=True)
class Scope:
    account: int
    cutoff: int
    start: date
    end: date


FILTER = "account_id=%s AND published_seq<=%s AND grant_day >= %s AND grant_day < %s"


def args_for(scope, authorized_account):
    if authorized_account != scope.account:
        raise ValueError("export scope does not match authorized account")
    return (scope.account, scope.cutoff, scope.start, scope.end)


def page(conn, scope, authorized_account, cursor=None):
    args = args_for(scope, authorized_account)
    clause = ""
    if cursor is not None:
        last_day, last_ref = cursor
        clause = " AND (grant_day < %s OR (grant_day=%s AND grant_ref < %s))"
        args += (last_day, last_day, last_ref)
    return sql(conn, """SELECT grant_day,grant_ref,amount_cent FROM export_grant WHERE """
               + FILTER + clause + " ORDER BY grant_day DESC,grant_ref DESC LIMIT 2", args)


def total(conn, scope, authorized_account):
    ((count, cents),) = sql(conn, "SELECT COUNT(*),COALESCE(SUM(amount_cent),0) FROM export_grant WHERE "
                           + FILTER, args_for(scope, authorized_account))
    return count, int(cents)


def first(conn, authorized_account, start, end):
    # Use the same primary or a read endpoint known to have applied the cutoff.
    sql(conn, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    sql(conn, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    try:
        ((cutoff,),) = sql(conn, "SELECT published_seq FROM export_account WHERE account_id=%s", (authorized_account,))
        scope = Scope(authorized_account, cutoff, start, end)
        rows, totals = page(conn, scope, authorized_account), total(conn, scope, authorized_account)
        conn.commit()
        return scope, rows, totals
    except BaseException:
        conn.rollback()
        raise
