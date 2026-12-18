"""Rebuild a small, closed payment history. One publisher, immutable inputs, one currency."""
from uuid import UUID, uuid4

from coverage_manifest import Rejected, check_input, window_id
from verify import AGGREGATE, CREATE_DAILY, READ_RAW, READ_ROLLUP


def query(db, sql):
    return str(db.query(sql, "TSV")).strip()


def source(batch):
    if type(batch) is not int or not 0 < batch < 2**64:
        raise ValueError("positive UInt64 release number required")
    return f"input_{batch}"


def table_id(db, name):
    # Only internal names generated from a validated batch or UUID are used.
    value = query(db, f"SELECT uuid FROM system.tables WHERE database='pay' AND name='{name}'")
    if not value or not UUID(value).int:
        raise Rejected("missing table identity")
    return value


def init(db, *, window):
    """Supply a fixed Beijing calendar, or explicitly opt into external checks with None."""
    calendar = window_id(window)
    db.query("CREATE DATABASE pay ENGINE=Atomic")
    db.query("""CREATE TABLE pay.history (
        merchant_id UInt64, payment_id UInt64, revision UInt64,
        paid_at DateTime('UTC'), channel String, buyer_id UInt64, amount_cents UInt64,
        included UInt8
    ) ENGINE=MergeTree ORDER BY (merchant_id, payment_id, revision)""")
    # Separate from the append-only MV target. Only EXCHANGE changes the serving table.
    db.query(CREATE_DAILY.format(table="pay.live"))
    db.query("""CREATE TABLE pay.plans (
        batch UInt64, frozen UUID, previous UUID, candidate UUID, token UUID,
        calendar String, manifest_hash String
    ) ENGINE=MergeTree ORDER BY batch""")
    db.query(f"""INSERT INTO pay.plans (batch,candidate,calendar,manifest_hash)
        VALUES (0,'{table_id(db, 'live')}','{calendar}','-')""")


def seal(db, batch):
    db.query(f"""CREATE TABLE pay.{source(batch)} ENGINE=MergeTree
        ORDER BY (merchant_id, payment_id, revision) AS SELECT * FROM pay.history""")


def current(batch):
    return f"""SELECT v.1 AS paid_at, v.2 AS channel, v.3 AS buyer_id, v.4 AS amount_cents
        FROM (SELECT argMax(tuple(paid_at,channel,buyer_id,amount_cents,included),revision) AS v
              FROM pay.{source(batch)} GROUP BY merchant_id,payment_id)
        WHERE v.5=1"""


def reference(batch):
    # Independent selection and direct aggregation for the acceptance check.
    return f"""SELECT * FROM (
        SELECT * FROM pay.{source(batch)} ORDER BY revision DESC LIMIT 1 BY merchant_id,payment_id
    ) WHERE included=1"""


def validate(db, batch):
    name = source(batch)
    if not query(db, f"SELECT 1 FROM pay.{name} LIMIT 1"):
        raise Rejected("missing history")
    bad = query(db, f"""SELECT merchant_id,payment_id,revision FROM pay.{name}
        GROUP BY merchant_id,payment_id,revision
        HAVING merchant_id=0 OR payment_id=0 OR revision=0 OR max(included)>1 OR min(buyer_id)=0
            OR uniqExact(tuple(paid_at,channel,buyer_id,amount_cents,included))>1 LIMIT 1""")
    if bad:
        raise Rejected("invalid or conflicting revision")
    # The original sumState uses UInt64. Bound even the total across all dates and channels.
    if int(query(db, f"SELECT sum(toUInt128(amount_cents)) FROM ({reference(batch)})")) >= 2**64:
        raise Rejected("amount exceeds UInt64")


def daily(db, table="live"):
    return query(db, READ_ROLLUP.format(source=f"pay.{table}"))


def period(db, table="live"):
    return query(db, f"""SELECT countMerge(orders_state), sumMerge(amount_state),
        uniqExactMerge(buyers_state) FROM pay.{table}""")


def audit(db, batch, table):
    truth = reference(batch)
    expected = query(db, READ_RAW.format(source=f"({truth})"))
    if daily(db, table) != expected:
        raise Rejected("daily totals differ")
    # Equal counts alone can hide a different buyer. Check |A union B| = |A| = |B| per bucket.
    union = query(db, f"""SELECT paid_day, channel, uniqExactMerge(buyers_state)
        FROM (SELECT paid_day, channel, buyers_state FROM pay.{table}
              UNION ALL
              SELECT toDate(paid_at, 'Asia/Shanghai') AS paid_day, channel, uniqExactState(buyer_id)
              FROM ({truth}) GROUP BY paid_day, channel)
        GROUP BY paid_day, channel ORDER BY paid_day, channel""")
    baseline = query(db, f"""SELECT toDate(paid_at, 'Asia/Shanghai') AS paid_day,
        channel, uniqExact(buyer_id) FROM ({truth}) GROUP BY paid_day, channel
        ORDER BY paid_day, channel""")
    if union != baseline:
        raise Rejected("buyer identities differ")
    totals = query(db, f"SELECT count(),sum(amount_cents),uniqExact(buyer_id) FROM ({truth})")
    if period(db, table) != totals:
        raise Rejected("period totals differ")


def build(db, batch, table):
    db.query(f"CREATE TABLE pay.{table} AS pay.live")
    sql = AGGREGATE.format(source=f"({current(batch)})")
    db.query(f"INSERT INTO pay.{table} {sql}")


def publish(db, batch, *, manifest=None, prepare=build, checkpoint=lambda stage: None):
    """Finish any recorded exchange before accepting a newer batch. Never swap twice."""
    name = source(batch)
    plan = query(db, """SELECT batch,frozen,previous,candidate,token,calendar,manifest_hash FROM pay.plans
                        ORDER BY batch DESC LIMIT 1""").split("\t")
    latest, frozen, previous, candidate, token, calendar, pinned = plan
    active = table_id(db, "live")
    if active == candidate:
        if batch < int(latest):
            return "stale"
        if batch == int(latest):
            if table_id(db, name) != frozen:
                raise Rejected("released input changed")
            check_input(db, name, batch, calendar, manifest, pinned=pinned)
            return "active"
        frozen = table_id(db, name)
        validate(db, batch)
        pinned = check_input(db, name, batch, calendar, manifest)
        token = str(uuid4())
        table = "stage_" + UUID(token).hex
        prepare(db, batch, table)
        audit(db, batch, table)
        candidate = table_id(db, table)
        db.query(f"""INSERT INTO pay.plans VALUES
            ({batch},'{frozen}','{active}','{candidate}','{token}','{calendar}','{pinned}')""")
        checkpoint("planned")
        # The publisher may have waited after recording the plan. Use the original proof.
        if calendar != "-":
            if table_id(db, name) != frozen or table_id(db, table) != candidate:
                raise Rejected("prepared table changed")
            check_input(db, name, batch, calendar, manifest, pinned=pinned)
    elif active == previous and batch == int(latest):
        table = "stage_" + UUID(token).hex
        if table_id(db, name) != frozen or table_id(db, table) != candidate:
            raise Rejected("prepared table changed")
        validate(db, batch)
        check_input(db, name, batch, calendar, manifest, pinned=pinned)
        audit(db, batch, table)
    else:
        raise Rejected("resolve pending or unknown release first")
    db.query(f"EXCHANGE TABLES pay.live AND pay.{table}")
    checkpoint("exchanged")
    if table_id(db, "live") != candidate:
        raise Rejected("unexpected live UUID")
    return "published"
