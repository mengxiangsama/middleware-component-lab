"""Single-site campaign example. Use a fresh SQLite connection per request.

Use legacy transaction control and isolation_level=None. Do not pin a snapshot.
The trusted application supplies campaign/member IDs and a canonical request ID.
"""


class RefreshRequired(Exception):
    """Discard this result. Reload current terms before a new claim."""


def active(db, campaign):
    return db.execute(
        """SELECT revision, closes_at FROM campaign
           WHERE id=? AND enabled=1 AND closes_at>unixepoch()""",
        (campaign,),
    ).fetchone()


def page(db, cache, campaign):
    if db.in_transaction:
        raise ValueError("page needs fresh committed reads")
    gate = active(db, campaign)
    if gate is None:
        return None
    revision, closes_at = gate
    # IDs are internal integers. Never reuse a revision, even after reopening.
    key = f"coupon:{campaign}:v{revision}"
    text = cache.get(key)
    if text is None:
        row = db.execute(
            "SELECT terms FROM campaign WHERE id=? AND revision=?",
            (campaign, revision),
        ).fetchone()
        if row is None:
            raise RefreshRequired
        text = row[0]
        # Absolute Unix seconds. Skip dates outside this lab's protocol range.
        if 30 * 86400 < closes_at <= 2**31 - 1:
            cache.put(key, text, closes_at)
    if active(db, campaign) != gate:
        raise RefreshRequired
    return revision, text


def claim(db, campaign, member, request, revision):
    """One coupon per member per campaign. A returned ID is a committed receipt."""
    if db.in_transaction or getattr(db, "autocommit", None) is True:
        raise ValueError("claim requires a fresh connection with legacy transaction control")
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            """SELECT id, request, revision FROM coupon
               WHERE campaign=? AND member=?""",
            (campaign, member),
        ).fetchone()
        if prior:
            if prior[1] != request:
                return "already_claimed", None
            if prior[2] != revision:
                return "conflict", None
            return "replay", prior[0]

        # Decide eligibility only after acquiring the writer lock.
        gate = active(db, campaign)
        if gate is None:
            return "closed", None
        if gate[0] != revision:
            return "stale", None
        issued = db.execute(
            """INSERT INTO coupon(campaign, member, request, revision)
               VALUES (?, ?, ?, ?)""",
            (campaign, member, request, revision),
        )
        return "issued", issued.lastrowid
