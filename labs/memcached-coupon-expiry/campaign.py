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


RECEIPTS = """
CREATE TABLE campaign_publication(
    campaign INTEGER NOT NULL REFERENCES campaign(id),
    request TEXT NOT NULL,
    expected INTEGER NOT NULL,
    enabled INTEGER NOT NULL,
    closes_at INTEGER NOT NULL,
    terms TEXT NOT NULL,
    PRIMARY KEY(campaign, request),
    UNIQUE(campaign, expected)
) STRICT;
"""


def publish(db, campaign, request, expected, enabled, closes_at, terms):
    """Apply an approved full snapshot. A replay returns the historical revision."""
    if db.in_transaction or getattr(db, "autocommit", None) is True or db.isolation_level is not None:
        raise ValueError("use an idle legacy connection with isolation_level=None")
    if not all(type(n) is int and 0 < n < 2**63 for n in (campaign, expected, closes_at)):
        raise ValueError("invalid campaign, revision or deadline")
    if type(enabled) is not int or enabled not in (0, 1):
        raise ValueError("enabled must be 0 or 1")
    if not all(isinstance(s, str) and s.strip() and s.isascii() and s.isprintable()
               and len(s) <= 256 for s in (request, terms)):
        raise ValueError("expected short printable ASCII request and terms")
    payload = (expected, enabled, closes_at, terms)
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            """SELECT expected, enabled, closes_at, terms FROM campaign_publication
               WHERE campaign=? AND request=?""", (campaign, request)
        ).fetchone()
        if prior:
            return ("replay", expected + 1) if prior == payload else ("conflict", None)
        written = db.execute(
            """UPDATE campaign SET revision=revision+1, enabled=?, closes_at=?, terms=?
               WHERE id=? AND revision=?""", (enabled, closes_at, terms, campaign, expected)
        )
        if written.rowcount != 1:
            return "stale", None
        db.execute(
            """INSERT INTO campaign_publication(campaign, request, expected, enabled, closes_at, terms)
               VALUES (?, ?, ?, ?, ?, ?)""", (campaign, request, *payload)
        )
        return "published", expected + 1
