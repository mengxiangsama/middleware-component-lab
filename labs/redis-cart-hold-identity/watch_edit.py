"""Optimistic edit for a dedicated, expiring Redis key per cart SKU."""
from redis.exceptions import WatchError


def queue_edit(pipe, key, expected, qty):
    """Pipe already WATCHes key; expected is (hold_id, revision) from prior read."""
    if type(qty) is not int or not 1 <= qty <= 1000:
        raise ValueError("quantity outside sample limits")
    value = pipe.get(key)
    if value is None:
        return "MISSING"
    deadline = pipe.execute_command("PEXPIRETIME", key)
    if deadline == -2:
        return "MISSING"
    if deadline == -1:
        return "NO_DEADLINE"
    hold_id, current_qty, rev = value.split("|")
    if not hold_id or not current_qty.isdecimal() or not rev.isdecimal():
        raise ValueError("unexpected stored value")
    if expected != (hold_id, int(rev)):
        return "STALE"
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
    except WatchError:
        return "CONFLICT"
