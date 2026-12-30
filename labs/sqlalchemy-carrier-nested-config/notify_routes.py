"""PostgreSQL hints for one route cache. The database remains authoritative."""
from contextlib import contextmanager

import psycopg


def install(connection):
    """One-time migration on the schema containing carrier_routing."""
    connection.execute("""
        CREATE FUNCTION route_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_notify('route_changed', '');
            RETURN NULL;
        END
        $$;
        CREATE TRIGGER route_change AFTER UPDATE ON carrier_routing
        FOR EACH STATEMENT EXECUTE FUNCTION route_change()
    """)


def refresh(listener, cache):
    row = listener.execute(
        "SELECT revision FROM carrier_routing WHERE id=%s", (cache.route_id,)
    ).fetchone()
    if row is None:
        raise LookupError(cache.route_id)
    cache.committed(row[0])
    return cache.get()


@contextmanager
def subscribe(config, cache):
    """Use a dedicated session. Complete LISTEN before reading the current revision."""
    with psycopg.connect(**config, autocommit=True) as listener:
        listener.execute("LISTEN route_changed")
        refresh(listener, cache)
        yield listener


def poll(listener, cache, timeout):
    """Bound the wait for a hint. Also reconcile on timeout to cover missing hints."""
    events = list(listener.notifies(timeout=timeout, stop_after=1))
    return bool(events), refresh(listener, cache)
