"""Preview competition ranks from a frozen, all-eligible Redis score set."""


def preview(redis, key, *, expected, seats, budget, page_size):
    """Return the complete preview or raise. Budget is a number of people."""
    if any(type(n) is not int or n <= 0 for n in (expected, seats, page_size)):
        raise ValueError("positive count, seats and page size required")
    if type(budget) is not int or budget < 0:
        raise ValueError("invalid budget")

    def check_size():
        if redis("ZCARD", key) != expected:
            raise ValueError("snapshot count mismatch")

    check_size()
    index = str(min(expected, seats) - 1)
    boundary = redis("ZRANGE", key, index, index, "REV", "WITHSCORES")
    if len(boundary) != 1:
        raise ValueError("missing cutoff")
    cutoff = boundary[0][1]
    count = redis("ZCOUNT", key, str(cutoff), "+inf")
    if not min(expected, seats) <= count <= expected:
        raise ValueError("invalid cutoff count")
    if count > budget:
        raise ValueError(f"need {count} awards, budget {budget}")

    winners, seen = [], set()
    previous = None
    for start in range(0, count, page_size):
        stop = min(start + page_size, count)
        rows = redis("ZRANGE", key, str(start), str(stop - 1), "REV", "WITHSCORES")
        if len(rows) != stop - start:
            raise ValueError("incomplete page")
        for member, score in rows:
            if member in seen or score < cutoff or (previous is not None and score > previous):
                raise ValueError("inconsistent page")
            if score != previous:
                rank = len(winners) + 1
                previous = score
            seen.add(member)
            winners.append((member, rank))
    check_size()
    if previous != cutoff:
        raise ValueError("cutoff changed")
    return winners
