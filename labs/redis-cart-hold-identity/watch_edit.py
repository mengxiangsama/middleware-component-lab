"""Optimistic edit for a dedicated, expiring Redis key per cart SKU."""
import re

from redis.exceptions import ConnectionError, TimeoutError, WatchError


MAX_REVISION = 2147483647
HOLD_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def queue_edit(pipe, key, expected, qty):
    """Pipe already WATCHes key; expected is (hold_id, revision) from prior read."""
    if type(qty) is not int or not 1 <= qty <= 1000:
        raise ValueError("quantity outside sample limits")
    if (not isinstance(expected, tuple) or len(expected) != 2
            or not isinstance(expected[0], str) or not HOLD_ID.fullmatch(expected[0])
            or type(expected[1]) is not int or not 1 <= expected[1] <= MAX_REVISION):
        raise ValueError("invalid hold identity or revision")
    value = pipe.get(key)
    if value is None:
        return "MISSING"
    deadline = pipe.execute_command("PEXPIRETIME", key)
    if deadline == -2:
        return "MISSING"
    if deadline == -1:
        return "NO_DEADLINE"
    hold_id, current_qty, rev = value.split("|")
    if (not HOLD_ID.fullmatch(hold_id)
            or not re.fullmatch(r"[1-9][0-9]{0,3}", current_qty) or int(current_qty) > 1000
            or not re.fullmatch(r"[1-9][0-9]{0,9}", rev) or int(rev) > MAX_REVISION):
        raise ValueError("unexpected stored value")
    if expected != (hold_id, int(rev)):
        return "STALE"
    if int(rev) == MAX_REVISION:
        return "VERSION_LIMIT"
    pipe.multi()
    # XX guards existence; KEEPTTL retains the exact existing expiry.
    pipe.set(key, f"{hold_id}|{qty}|{int(rev)+1}", xx=True, keepttl=True)
    return None


def apply(client, key, expected, qty):
    try:
        with client.pipeline() as pipe:
            pipe.watch(key)
            state = queue_edit(pipe, key, expected, qty)
            if state is not None:
                return state
            return "UPDATED" if pipe.execute() == [True] else "MISSING"
    except WatchError as exc:
        # redis-py 5.2.1 also wraps transport failures in WatchError.
        # Recognize only the null EXEC reply. Unknown variants stay uncertain.
        if exc.args == ("Watched variable changed.",):
            return "CONFLICT"
        return "UNKNOWN"
    except (ConnectionError, TimeoutError):
        return "UNKNOWN"
