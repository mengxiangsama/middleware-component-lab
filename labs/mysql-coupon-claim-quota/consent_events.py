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


# Read the time in a new statement after waiting for locks. A statement's UTC_TIMESTAMP
# is fixed at its start, which can precede a long row-lock wait.
CLOCK = "TIMESTAMPDIFF(MICROSECOND,'1970-01-01 00:00:00',UTC_TIMESTAMP(3)) DIV 1000"
MAX_AGE_MS = 60_000


def db_ms(cur):
    cur.execute("SELECT " + CLOCK)
    return cur.fetchone()[0]


def checked_state(events, heads, now_ms):
    """Only an independently observed, fresh and matching head can enable a grant."""
    if not heads:
        return "head_missing", None
    history = sorted(heads)
    for (old_time, old_seq), (new_time, new_seq) in zip(history, history[1:]):
        if old_time == new_time or old_seq > new_seq:
            return "head_conflict", None
    observed, expected = history[-1]
    if observed > now_ms:
        return "head_future", None
    if now_ms - observed >= MAX_AGE_MS:
        return "head_expired", None
    state, epoch = resolve(events)
    if state in ("consent_gap", "consent_conflict"):
        return state, None
    high = max((seq for seq, _ in events), default=0)
    if high < expected:
        return "consent_tail", None
    if high > expected:
        return "head_behind", None
    return state, epoch


def locked_heads(cur, campaign, member):
    cur.execute("""SELECT observed_ms, head_seq FROM consent_head
                   WHERE tenant=7 AND campaign_id=%s AND member_id=%s FOR UPDATE""",
                (campaign, member))
    return cur.fetchall()


def lock_enrollment(cur, campaign, member, policies):
    require_transaction(cur)
    if not all(type(k) is int and 0 < k < 2**64 for k in (campaign, member)):
        raise ValueError("positive uint64 keys required")
    cur.execute("SELECT targeted FROM campaign WHERE tenant=7 AND campaign_id=%s FOR UPDATE",
                (campaign,))
    row = cur.fetchone()
    if not row or row[0] not in policies:
        raise ValueError("wrong campaign policy")
    cur.execute("""SELECT consented FROM campaign_audience
                   WHERE tenant=7 AND campaign_id=%s AND member_id=%s FOR UPDATE""",
                (campaign, member))
    if cur.fetchone() != (0,):
        raise ValueError("expected enrolled member with local consent disabled")
    return row[0]


def receive(cur, campaign, member, seq, allowed):
    """Caller commits before acknowledging, including gaps and conflicts."""
    if type(seq) is not int or not 0 < seq < 2**64:
        raise ValueError("positive uint64 sequence required")
    if type(allowed) is not int or allowed not in (0, 1):
        raise ValueError("consent must be 0 or 1")
    policy = lock_enrollment(cur, campaign, member, (3, 4))
    events = list(locked_history(cur, campaign, member))
    action = "replay"
    if (seq, allowed) not in events:
        cur.execute("INSERT INTO consent_event VALUES (7,%s,%s,%s,%s)",
                    (campaign, member, seq, allowed))
        events.append((seq, allowed))
        action = "stored"
    if policy == 3:
        return action, *resolve(events)
    return action, *checked_state(events, locked_heads(cur, campaign, member), db_ms(cur))


def confirm_head(cur, campaign, member, observed_ms, head_seq):
    """Trusted source only. Never stamp a delayed observation with its receipt time."""
    if type(observed_ms) is not int or not 0 < observed_ms <= 253402300799999:
        raise ValueError("positive observation time in Unix milliseconds required")
    if type(head_seq) is not int or not 0 < head_seq < 2**64:
        raise ValueError("positive uint64 head required")
    lock_enrollment(cur, campaign, member, (4,))
    events = locked_history(cur, campaign, member)
    heads = list(locked_heads(cur, campaign, member))
    action = "replay"
    if (observed_ms, head_seq) not in heads:
        cur.execute("INSERT INTO consent_head VALUES (7,%s,%s,%s,%s)",
                    (campaign, member, observed_ms, head_seq))
        heads.append((observed_ms, head_seq))
        action = "stored"
    return action, *checked_state(events, heads, db_ms(cur))


def event_snapshot(cur, campaign, policy=3):
    # UNION ALL keeps both append-only histories in one snapshot without multiplying rows.
    if policy not in (3, 4):
        raise ValueError("event-based campaign required")
    facts = """SELECT tenant,campaign_id,member_id,event_seq,allowed,
                      NULL AS observed_ms,NULL AS head_seq FROM consent_event"""
    if policy == 4:
        facts += """ UNION ALL SELECT tenant,campaign_id,member_id,NULL,NULL,
                                      observed_ms,head_seq FROM consent_head"""
    cur.execute(f"""SELECT a.member_id, a.returning_user, a.consented, a.refunded, a.test_user,
                           a.blocked, e.event_seq, e.allowed, e.observed_ms, e.head_seq, {CLOCK}
                    FROM campaign_audience a JOIN campaign c USING(tenant,campaign_id)
                    LEFT JOIN ({facts}) e USING(tenant,campaign_id,member_id)
                    WHERE a.tenant=7 AND a.campaign_id=%s AND c.targeted=%s
                    ORDER BY a.member_id""", (campaign, policy))
    rows = []
    for member, group in groupby(cur.fetchall(), key=lambda row: row[0]):
        entries = list(group)
        _, returning, local, refunded, test, blocked = entries[0][:6]
        if local:
            raise ValueError("mixed sources of consent")
        events = [row[6:8] for row in entries if row[6] is not None]
        if policy == 4:
            heads = [row[8:10] for row in entries if row[8] is not None]
            state, epoch = checked_state(events, heads, entries[0][10])
        else:
            state, epoch = resolve(events)
        rows.append((member, returning, int(state == "eligible"), refunded, test, blocked, epoch))
    return rows
