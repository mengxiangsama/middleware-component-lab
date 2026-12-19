"""Bounded, append-only consent history for one authoritative feed per member."""
from itertools import groupby

from pymysql.constants.SERVER_STATUS import SERVER_STATUS_IN_TRANS


def require_transaction(cur):
    if not cur.connection.server_status & SERVER_STATUS_IN_TRANS:
        raise ValueError("explicit transaction required")


def resolve(events):
    """An epoch starts at the first grant after the last withdrawal."""
    if not events:
        return "consent_missing", None
    # The primary key collapses identical deliveries but retains both conflicting values.
    by_seq = dict(events)
    if len(by_seq) != len(events):
        return "consent_conflict", None
    high = max(by_seq)
    if len(by_seq) != high:  # positive integers numbered from one
        return "consent_gap", None
    if not by_seq[high]:
        return "ineligible", None
    withdrawn = max((seq for seq, allowed in events if not allowed), default=0)
    return "eligible", withdrawn + 1


def locked_history(cur, campaign, member):
    """Both writers first lock the campaign, then the member, then this history."""
    cur.execute("""SELECT event_seq, allowed FROM consent_event
                   WHERE tenant=7 AND campaign_id=%s AND member_id=%s FOR UPDATE""",
                (campaign, member))
    return cur.fetchall()


def receive(cur, campaign, member, seq, allowed):
    """Caller commits before acknowledging, including gaps and conflicts."""
    require_transaction(cur)
    if not all(type(k) is int and 0 < k < 2**64 for k in (campaign, member, seq)):
        raise ValueError("positive uint64 keys required")
    if type(allowed) is not int or allowed not in (0, 1):
        raise ValueError("consent must be 0 or 1")
    cur.execute("SELECT targeted FROM campaign WHERE tenant=7 AND campaign_id=%s FOR UPDATE",
                (campaign,))
    if cur.fetchone() != (3,):
        raise ValueError("event-based campaign required")
    cur.execute("""SELECT consented FROM campaign_audience
                   WHERE tenant=7 AND campaign_id=%s AND member_id=%s FOR UPDATE""",
                (campaign, member))
    if cur.fetchone() != (0,):
        raise ValueError("expected enrolled member with local consent disabled")
    history = locked_history(cur, campaign, member)
    if (seq, allowed) in history:
        return "replay", *resolve(history)
    cur.execute("INSERT INTO consent_event VALUES (7,%s,%s,%s,%s)",
                (campaign, member, seq, allowed))
    return "stored", *resolve([*history, (seq, allowed)])


def event_snapshot(cur, campaign):
    # A single consistent read binds all flags and the consent epoch before Java runs.
    cur.execute("""SELECT a.member_id, a.returning_user, a.consented, a.refunded, a.test_user,
                          a.blocked, e.event_seq, e.allowed
                   FROM campaign_audience a JOIN campaign c USING(tenant,campaign_id)
                   LEFT JOIN consent_event e USING(tenant,campaign_id,member_id)
                   WHERE a.tenant=7 AND a.campaign_id=%s AND c.targeted=3
                   ORDER BY a.member_id""", (campaign,))
    rows = []
    for member, group in groupby(cur.fetchall(), key=lambda row: row[0]):
        entries = list(group)
        _, returning, local, refunded, test, blocked = entries[0][:6]
        if local:
            raise ValueError("mixed sources of consent")
        state, epoch = resolve([row[6:] for row in entries if row[6] is not None])
        rows.append((member, returning, int(state == "eligible"), refunded, test, blocked, epoch))
    return rows
