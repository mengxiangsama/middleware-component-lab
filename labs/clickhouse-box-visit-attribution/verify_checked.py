from verify_attribution import START, insert
from verify_closed_report import setup
from closed_report import archive, manifest, rows


def pay(cents=320):
    return dict(id=101, shop_id=4, box_id=17, buyer_id=51, paid_ms=START+500, cents=cents)


def view(offset, entry):
    return dict(shop_id=4, box_id=17, buyer_id=51, view_ms=START+offset,
                action="detail", entry=entry)


def seed(db, table, version, data):
    insert(db, table, [{**r, "source_version": version} for r in data])


def certificate(version, payments, prior, today):
    return {key: (version, *manifest(batch))
            for key, batch in (("p", payments), ("prev", prior), ("v", today))}


class AfterChecks:
    """Inject a commit on a separate client when attribution is about to run."""
    def __init__(self, db, change):
        self.db = db
        self.change = change
        self.checked = 0
        self.fired = False

    def before(self):
        assert self.checked == 3 and not self.fired
        self.change()
        self.fired = True

    def query(self, sql, format=None, params=None):
        if "ASOF LEFT JOIN" in sql:
            self.before()
        result = self.db.query(sql, format, params)
        if "source_version={version:UInt64}" in sql:
            self.checked += 1
        return result

    def checked_query(self, *args):
        self.before()
        return self.db.checked_query(*args)


def run(db):
    from subprocess import CalledProcessError
    setup(db)
    prior, late = view(-1000, "search"), view(100, "home")
    payment = pay()

    def prepare(ver, include_late=False):
        today = [late] if include_late else []
        seed(db, "paid_boxes", ver, [payment])
        seed(db, "box_views", ver, [prior, *today])
        return certificate(ver, [payment], [prior], today)

    def insert_during_lookup(ver, checked):
        cert = prepare(ver)
        session = AfterChecks(db, lambda: seed(db, "box_views", ver, [late]))
        status, result = archive(session, ver, START, cert, checked=checked)
        assert session.fired and status == "ARCHIVED"
        assert [(row["order_id"], row["paid_cents"]) for row in result] == [(101, 320)]
        return cert, result

    # Negative control: a writer breaks the original immutable-version contract.
    first, wrong = insert_during_lookup(1, False)
    assert wrong[0]["credited_entry"] == "home"
    assert archive(db, 1, START, first) == ("REPLAY", wrong)
    assert archive(db, 1, START, first, checked=True) == ("REPORT_CONFLICT", None)

    second, frozen = insert_during_lookup(2, True)
    assert frozen[0]["credited_entry"] == "search"
    assert frozen[0]["credited_view_ms"] == prior["view_ms"]
    assert archive(db, 2, START, second, checked=True) == ("REPLAY", frozen)
    assert archive(db, 2, START, second) == ("REPORT_CONFLICT", None)
    assert archive(db, 12, START, second, checked=True) == ("UNRECONCILED:v", None)
    print("PASS same-version view after checks: reread=home, checked=search; both 101 / 320 cents")

    third = prepare(3, include_late=True)
    assert archive(db, 2, START, third, checked=True) == ("REPORT_CONFLICT", None)
    assert archive(db, 3, START, third, checked=True) == ("ARCHIVED", wrong)
    assert archive(db, 2, START, second, checked=True) == ("REPLAY", frozen)
    print("PASS stale claims refused for new ID; corrected version=home; original replay=search")

    fourth = prepare(4)
    extra = {**pay(700), "id": 102}
    session = AfterChecks(db, lambda: seed(db, "paid_boxes", 4, [extra]))
    assert archive(session, 4, START, fourth, checked=True) == ("ARCHIVED", frozen)
    assert session.fired
    assert archive(db, 14, START, fourth, checked=True) == ("UNRECONCILED:p", None)
    assert archive(db, 5, START, certificate(5, [], [], []), checked=True) == ("ARCHIVED", [])
    seed(db, "paid_boxes", 6, [payment])
    state, result = archive(db, 6, START, certificate(6, [payment], [], []), checked=True)
    assert state == "ARCHIVED" and result[0]["result"] == "no_qualifying_view"
    assert result[0]["credited_entry"] is None and result[0]["paid_cents"] == 320
    print("PASS extra payment excluded; empty report archived; sealed empty views keep 320 unassigned")

    # Simulate a broken export. ClickHouse must reject the data before any archive INSERT.
    class BrokenStream:
        query = db.query

        def checked_query(self, sql, structure, data, params):
            return db.checked_query(sql, structure, data + "{broken\n", params)

    current = prepare(7)
    try:
        archive(BrokenStream(), 7, START, current, checked=True)
    except CalledProcessError as error:
        assert b"JSONEachRow" in error.stderr
    else:
        raise AssertionError("truncated input accepted")
    class MissingView:
        query = db.query

        def checked_query(self, sql, structure, data, params):
            payment_only = data.splitlines(keepends=True)[0]
            return db.checked_query(sql, structure, payment_only, params)

    assert archive(MissingView(), 7, START, current, checked=True) == ("EXTERNAL_COUNT_MISMATCH", None)
    assert not rows(db, "SELECT report_id FROM closed_attribution WHERE report_id=7")
    assert archive(db, 7, START, current, checked=True) == ("ARCHIVED", frozen)
    print("PASS malformed JSON or missing final view -> no report; intact retry -> archived")

    # Exercise the stdin paths, including an archive too big for one argv string on Linux.
    label = "详情页\nA\t'\\B"
    large = [{**payment, "id": 2**63+i} for i in range(1200)]
    visits = [view(100, label)]
    seed(db, "paid_boxes", 8, large)
    seed(db, "box_views", 8, visits)
    batch = certificate(8, large, [], visits)
    state, result = archive(db, 8, START, batch, checked=True)
    assert state == "ARCHIVED"
    assert [row["order_id"] for row in result] == [r["id"] for r in large]
    assert all(row["credited_entry"] == label and row["paid_cents"] == 320 for row in result)
    assert archive(db, 8, START, batch, checked=True) == ("REPLAY", result)
    assert rows(db, "SELECT report_id FROM closed_attribution ORDER BY report_id") == [
        {"report_id": i} for i in range(1, 9)]
    assert not rows(db, "SELECT name FROM system.tables WHERE name='checked_input'")
    print("PASS 1200 UInt64 orders and escaped entry replay; 8 report IDs, no external table retained")
