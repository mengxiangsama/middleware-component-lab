"""Integer discount allocation and same-payment line refund; no provider connection."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import re
import signal
import sys

import pymysql
from run_lab import (HERE, Evidence, apply_evidence, lock_payment, note_unknown, perform,
                     request_row, reserve, totals, transaction, wait_on_payment)
from verify import interrupt, main
from zero_return import find_return, return_counts


def distribute(cents, weights):
    """Largest remainder, tie by stable line ID. Allocate only to eligible weights."""
    total = sum(weights.values())
    if not 0 <= cents <= total or any(weight < 0 for weight in weights.values()):
        raise ValueError("discount exceeds its eligible base")
    if not cents:
        return {line: 0 for line in weights}
    parts = {line: divmod(weight * cents, total) for line, weight in weights.items()}
    bases = {line: base for line, (base, _) in parts.items()}
    remaining = cents - sum(bases.values())
    for line in sorted(parts, key=lambda line: (-parts[line][1], line))[:remaining]:
        bases[line] += 1
    assert sum(bases.values()) == cents and all(0 <= bases[k] <= weights[k] for k in bases)
    return bases


def line_snapshot(lines, coupon, promotion):
    # Example policy only: one coupon first on eligible items, then whole-order
    # promotion proportionally on the remaining merchandise. Thresholds are
    # evaluated upstream, and shipping/tax aren't part of this fixture.
    by_id = {line: (qty, gross, eligible) for line, qty, gross, eligible in lines}
    if not by_id or len(by_id) != len(lines) or any(qty <= 0 or gross < 0
                                                     for qty, gross, _ in by_id.values()):
        raise ValueError("invalid or repeated order line")
    c = distribute(coupon, {line: gross if eligible else 0
                            for line, (_, gross, eligible) in by_id.items()})
    p = distribute(promotion, {line: gross - c[line] for line, (_, gross, _) in by_id.items()})
    return tuple((line, qty, gross, c[line], p[line], gross - c[line] - p[line])
                 for line, (qty, gross, _) in sorted(by_id.items()))


def save_snapshot(cur, payment_id, paid, snapshot):
    if sum(line[-1] for line in snapshot) != paid:
        raise ValueError("paid amount must match the snapshotted line totals")
    cur.execute("INSERT INTO captured_payment VALUES (%s,%s,'CNY',%s)",
                (payment_id, f"fixture-trade-{payment_id}", paid))
    cur.executemany("INSERT INTO paid_order_line VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    [(payment_id, *line) for line in snapshot])


def reserve_line(cur, payment, key, line_id, qty, *, allow_zero=False):
    if type(payment) is not int or type(line_id) is not int:
        raise ValueError("integer payment and line IDs required")
    if type(qty) is not int or qty <= 0 or not re.fullmatch(rb"[A-Za-z0-9_-]{1,32}", key):
        raise ValueError("stable request key and positive quantity required")
    if lock_payment(cur, payment) is None:
        return ("missing_payment",)
    # Payment lock first, including retries; all state writes use it too.
    local = find_return(cur, payment, key)
    if local:
        if local[:2] != (line_id, qty):
            return ("conflict",)
        return ("replay", local[2], None, 0)
    previous = request_row(cur, payment, key)
    if previous is not None:
        cur.execute("SELECT line_id,quantity FROM refund_line_claim WHERE payment_id=%s AND request_key=%s",
                    (payment, key))
        if cur.fetchone() != (line_id, qty):
            return ("conflict",)
        amount, state, ref = previous
        return ("replay", state, ref, amount)

    cur.execute("SELECT quantity,net_cent FROM paid_order_line WHERE payment_id=%s AND line_id=%s",
                (payment, line_id))
    line = cur.fetchone()
    if line is None:
        return ("missing_line",)
    original_qty, net = line
    cur.execute("""SELECT COALESCE(SUM(CASE WHEN r.state='SUCCEEDED' THEN c.quantity END),0),
                          COALESCE(SUM(CASE WHEN r.state='SUCCEEDED' THEN r.amount_cent END),0),
                          COALESCE(SUM(r.state IN ('HELD','UNKNOWN')),0)
                   FROM refund_line_claim c JOIN refund_request r USING (payment_id,request_key)
                   WHERE c.payment_id=%s AND c.line_id=%s""", (payment, line_id))
    returned, refunded, pending = map(int, cur.fetchone())
    # A policy switch only changes admission, never previously recorded quantities.
    accepted, awaiting = return_counts(cur, payment, line_id)
    returned += accepted
    if pending or awaiting:
        return ("line_pending",)
    if qty > original_qty - returned:
        return ("over_quantity",)
    if refunded != net * returned // original_qty:
        raise RuntimeError("historical line ledger mismatch; reconcile before proceeding")
    amount = net * (returned + qty) // original_qty - refunded
    if amount == 0:
        if allow_zero is not True:
            return ("zero_cash_requires_policy",)
        cur.execute("""INSERT INTO zero_cash_return
                       (payment_id,request_key,line_id,quantity,state)
                       VALUES (%s,%s,%s,%s,'AWAITING_RETURN')""", (payment, key, line_id, qty))
        return ("awaiting_return", "AWAITING_RETURN", None, 0)
    answer = reserve(cur, payment, key, amount)
    if answer[0] != "created":
        return answer
    cur.execute("INSERT INTO refund_line_claim VALUES (%s,%s,%s,%s)",
                (payment, key, line_id, qty))
    return (*answer, amount)


def run(config, _data, *, expected_version="8.0.46"):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("SELECT VERSION(),@@default_storage_engine")
        assert cur.fetchone() == (expected_version, "InnoDB")
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE refund_line_lab")
    cfg = dict(config, database="refund_line_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as obs:
        for file in ("schema.sql", "line-schema.sql"):
            for ddl in (HERE / file).read_text().split(";"):
                if ddl.strip():
                    obs.execute(ddl)
        lines = [(20, 2, 5001, True), (30, 3, 5001, True), (40, 1, 999, False)]
        snap = line_snapshot(lines, 1001, 1999)
        assert snap == ((20,2,5001,501,899,3601), (30,3,5001,500,900,3601), (40,1,999,0,200,799))
        assert line_snapshot(lines[::-1], 1001, 1999) == snap
        assert line_snapshot(lines, 0, 0) != snap  # different, later quote isn't used to refund
        try:
            perform(cfg, save_snapshot, 99, 8000, snap)
        except ValueError:
            pass
        else:
            raise AssertionError("mismatched captured amount accepted")
        assert lock_payment(obs, 99) is None
        perform(cfg, save_snapshot, 1, 8001, snap)
        obs.execute("SELECT line_id,quantity,gross_cent,coupon_cent,promotion_cent,net_cent "
                    "FROM paid_order_line WHERE payment_id=1 ORDER BY line_id")
        assert obs.fetchall() == snap

        def reserve_here(key, line, qty, payment=1):
            return perform(cfg, reserve_line, payment, key, line, qty)

        def settle(key, answer, outcome="SUCCEEDED", payment=1):
            return perform(cfg, apply_evidence, payment, key,
                           Evidence(f"fixture-trade-{payment}".encode(), "CNY", answer[2], answer[3], outcome))

        def contender(ready):
            with transaction(cfg) as cur:
                cur.execute("SELECT CONNECTION_ID()")
                ready.set_result(cur.fetchone()[0])
                return reserve_line(cur, 1, b"other-key", 20, 1)

        # Claim and money hold commit together; conflicting requests see only committed state.
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction(cfg) as cur:
                a = reserve_line(cur, 1, b"a-unknown", 20, 1)
                assert a == ("created", "HELD", b"p1-a-unknown", 1800)
                cur.execute("SELECT CONNECTION_ID()")
                owner = cur.fetchone()[0]
                ready = Future()
                competing = pool.submit(contender, ready)
                wait_on_payment(obs, owner, ready.result(timeout=4))
                assert totals(obs, 1) == (0,0)
                obs.execute("SELECT COUNT(*) FROM refund_line_claim WHERE payment_id=1")
                assert obs.fetchone() == (0,)
            assert competing.result(timeout=8) == ("line_pending",)
        assert perform(cfg, note_unknown, 1, b"a-unknown")
        assert totals(obs, 1) == (1800,0)
        assert reserve_here(b"a-unknown", 20, 1) == ("replay","UNKNOWN",a[2],1800)
        assert reserve_here(b"a-unknown", 20, 2) == ("conflict",)
        assert reserve_here(b"a-unknown", 30, 1) == ("conflict",)
        b = reserve_here(b"b-two", 30, 2)
        assert b[3] == 2400  # another line may proceed even while A is unknown
        assert settle(b"b-two", b) == "applied"
        assert totals(obs, 1) == (1800,2400)
        assert reserve_here(b"a-still-pending", 20, 1) == ("line_pending",)
        assert settle(b"a-unknown", a, "REJECTED") == "applied"
        assert settle(b"a-unknown", a) == "needs_reconciliation"
        assert totals(obs, 1) == (0,2400)

        class Injected(Exception):
            pass

        try:
            with transaction(cfg) as cur:
                assert reserve_line(cur, 1, b"aborted", 20, 1)[0] == "created"
                raise Injected
        except Injected:
            pass
        assert request_row(obs, 1, b"aborted") is None and totals(obs, 1) == (0,2400)
        obs.execute("SELECT COUNT(*) FROM refund_line_claim WHERE payment_id=1 AND request_key='aborted'")
        assert obs.fetchone() == (0,)

        for key, line, qty, expected in [(b"a-first",20,1,1800), (b"a-last",20,1,1801),
                                          (b"b-last",30,1,1201), (b"c-full",40,1,799)]:
            claim = reserve_here(key, line, qty)
            assert claim == ("created","HELD",b"p1-"+key,expected)
            assert settle(key, claim) == "applied"
            assert settle(key, claim) == "duplicate"
            assert reserve_here(key, line, qty) == ("replay","SUCCEEDED",claim[2],expected)
        assert totals(obs, 1) == (0,8001)
        assert reserve_here(b"excess-qty", 20, 1) == ("over_quantity",)
        assert perform(cfg, reserve, 1, b"excess-cent", 1) == ("over_budget",)
        obs.execute("""SELECT c.line_id,SUM(c.quantity),SUM(r.amount_cent)
                       FROM refund_line_claim c JOIN refund_request r USING(payment_id,request_key)
                       WHERE c.payment_id=1 AND r.state='SUCCEEDED' GROUP BY c.line_id ORDER BY c.line_id""")
        assert obs.fetchall() == ((20,2,3601),(30,3,3601),(40,1,799))
        obs.execute("SELECT line_id,quantity,gross_cent,coupon_cent,promotion_cent,net_cent "
                    "FROM paid_order_line WHERE payment_id=1 ORDER BY line_id")
        assert obs.fetchall() == snap

        # Separate fixture: an existing payment-level hold leaves insufficient money
        # for an otherwise eligible line. No partial line claim is left behind.
        perform(cfg, save_snapshot, 2, 8001, snap)
        assert perform(cfg, reserve, 2, b"prior-hold", 7500)[0] == "created"
        assert reserve_here(b"c-blocked-budget", 40, 1, payment=2) == ("over_budget",)
        assert request_row(obs, 2, b"c-blocked-budget") is None
        obs.execute("SELECT COUNT(*) FROM refund_line_claim WHERE payment_id=2")
        assert obs.fetchone() == (0,) and totals(obs, 2) == (7500,0)

        perform(cfg, save_snapshot, 3, 1, ((20,3,1,0,0,1),))
        assert reserve_here(b"zero-cash", 20, 1, payment=3) == ("zero_cash_requires_policy",)
        assert request_row(obs, 3, b"zero-cash") is None and totals(obs, 3) == (0,0)

    print("PASS: snapshot 11001 − coupon 1001 − promotion 1999 = paid 8001; line nets 3601/3601/799")
    print("PASS: unknown A keeps its 1800 hold; same line blocks, B can refund 2400; A rejected then recalculated")
    print("PASS: settled A 1800+1801, B 2400+1201, C 799; final refunded 8001, no duplicate, extra cent or unit")
    print("PASS: snapshot mismatch and zero-cash rejected; rollback and budget rejection left neither claim nor hold")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    assert len(sys.argv) == 4
    main(*(Path(arg).resolve() for arg in sys.argv[1:]), exercise=run)
