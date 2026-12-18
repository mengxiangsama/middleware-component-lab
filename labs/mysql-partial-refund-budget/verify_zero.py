"""Disposable local Docker instance. Never accepts an existing database connection."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import pymysql

import dispatch_recovery
import line_allocation
import run_lab
from dispatch_recovery import enqueue
from line_allocation import reserve_line, save_snapshot
from run_lab import (HERE, Evidence, apply_evidence, note_unknown, perform, request_row,
                     reserve, totals, transaction, wait_on_payment)
from verify import interrupt
from zero_return import Receipt, decide_return, find_return, return_counts

IMAGE = "mysql@sha256:2eefa37102820b382a2655dd5f0d3c237dc9e7101881cf8606f0552b134676ac"
VERSION = "8.4.13"


def docker(*args, password=None, timeout=20):
    env = os.environ.copy()
    if password:
        env["MYSQL_ROOT_PASSWORD"] = password
    return subprocess.run(["docker", *args], env=env, timeout=timeout, check=True,
                          stdout=subprocess.PIPE, text=True).stdout.strip()


@contextmanager
def isolated_mysql():
    if os.getenv("DOCKER_HOST") or not docker(
            "context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith("unix://"):
        raise RuntimeError("use a local Docker Unix socket context, without DOCKER_HOST")
    image = docker("image", "inspect", IMAGE, "--format", "{{.Id}}")
    name = "refund-zero-" + secrets.token_hex(8)
    password = secrets.token_hex(24)
    try:
        network = docker("network", "create", "--label", "lab=" + name, name)
        print("network", name, network, flush=True)
        cid = docker("run", "--detach", "--pull=never", "--name", name,
                     "--label", "lab=" + name, "--network", network,
                     "--tmpfs", "/var/lib/mysql:rw", "--publish", "127.0.0.1::3306",
                     "--env", "MYSQL_ROOT_PASSWORD", IMAGE, "--require-secure-transport=ON",
                     password=password, timeout=45)
        print("container", name, cid, image, flush=True)
        with TemporaryDirectory(prefix="refund-ca-") as folder:
            address, port = docker("port", cid, "3306/tcp").rsplit(":", 1)
            assert address == "127.0.0.1"
            ca = Path(folder) / "ca.pem"
            cfg = dict(host=address, port=int(port), user="root", password=password,
                       ssl_ca=str(ca), ssl_verify_cert=True, connect_timeout=2, read_timeout=10,
                       write_timeout=10, autocommit=True)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                try:
                    if not ca.exists():
                        pem = docker("exec", cid, "sh", "-c",
                                     "test ! -s /var/lib/mysql/ca.pem || cat /var/lib/mysql/ca.pem")
                        if "END CERTIFICATE" not in pem:
                            time.sleep(.3)
                            continue
                        ca.write_text(pem + "\n")
                    with closing(pymysql.connect(**cfg)) as conn, conn.cursor() as cur:
                        cur.execute("SELECT VERSION(),@@default_storage_engine")
                        assert cur.fetchone() == (VERSION, "InnoDB")
                        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
                        assert cur.fetchone()[1]
                    break
                except pymysql.err.OperationalError:
                    time.sleep(.4)
            else:
                raise RuntimeError("temporary MySQL not ready with TLS")
            print("MySQL", VERSION, "InnoDB TLS 127.0.0.1", port, flush=True)
            yield cfg
    finally:
        # Even after a failed start, only remove the container carrying this run's label.
        ids = docker("ps", "-aq", "--no-trunc", "--filter", "label=lab=" + name).splitlines()
        for owned in ids:
            if docker("inspect", "--format", "{{.Name}} {{.Image}}", owned) == "/" + name + " " + image:
                docker("rm", "-fv", owned)
        networks = docker("network", "ls", "-q", "--no-trunc", "--filter", "label=lab=" + name)
        for owned in networks.splitlines():
            if docker("network", "inspect", "--format", "{{.Name}}", owned) == name:
                docker("network", "rm", owned)
        print("cleanup complete", name, flush=True)


AWAITING = ("awaiting_return", "AWAITING_RETURN", None, 0)
CHECK = "needs_reconciliation"


def request(cur, payment, key, line, qty):
    return reserve_line(cur, payment, key, line, qty, allow_zero=True)


def clash(cfg, obs, first, second, while_locked):
    """Ensure the rival really waited on the payment row before the first commit."""
    def compete(ready):
        with transaction(cfg) as cur:
            cur.execute("SELECT CONNECTION_ID()")
            ready.set_result(cur.fetchone()[0])
            return second(cur)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(cfg) as cur:
            cur.execute("SELECT CONNECTION_ID()")
            owner = cur.fetchone()[0]
            result = first(cur)
            ready = Future()
            other = pool.submit(compete, ready)
            wait_on_payment(obs, owner, ready.result(timeout=4))
            while_locked()
        return result, other.result(timeout=8)


def optimized_settlement(cfg):
    # Test a service caller with assertions disabled. Send temporary credentials only on stdin.
    code = """
import json, sys
from run_lab import Evidence, apply_evidence, perform
evidence = Evidence(b'fixture-trade-1', 'CNY', b'p1-last', 1, 'SUCCEEDED')
result = perform(json.load(sys.stdin), apply_evidence, 1, b'last', evidence)
if __debug__ or result != 'applied':
    raise RuntimeError("optimized settlement failed")
print("python -O settlement returned", result)
"""
    subprocess.run([sys.executable, "-B", "-O", "-c", code], cwd=HERE, timeout=15,
                   input=json.dumps(cfg), text=True, check=True)


def decision_tests(cfg, obs):
    def call(fn, *args):
        return perform(cfg, fn, *args)

    def unchanged():
        assert return_counts(obs, 1, 20) == (0, 1)
        assert totals(obs, 1) == (999, 0)

    # Payment 1: A costs one cent for three units. B's entire 999 is already unknown.
    b = call(reserve_line, 1, b"other", 30, 1)
    assert b == ("created", "HELD", b"p1-other", 999)
    assert call(note_unknown, 1, b"other")
    assert call(request, 1, b"other", 20, 2) == ("conflict",)
    for payment, line in [(1, "20x"), (True, 20)]:
        try:
            call(request, payment, b"bad-id", line, 2)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid identity accepted")
        assert find_return(obs, 1, b"bad-id") is None
    assert call(reserve_line, 1, b"old", 20, 2) == ("zero_cash_requires_policy",)
    assert find_return(obs, 1, b"old") is None
    assert call(request, 1, b"old", 20, 2) == AWAITING
    refused = Receipt(1, b"old", 20, 2, b"recv-1", "REFUSED")
    assert call(decide_return, refused) == "applied"
    assert return_counts(obs, 1, 20) == (0, 0)
    assert call(request, 1, b"old", 20, 2) == ("replay", "REFUSED", None, 0)
    assert call(enqueue, 1, b"old", 1) == ("conflict",)
    assert call(request, 1, b"new", 20, 2) == AWAITING
    assert call(request, 1, b"new", 20, 1) == ("conflict",)
    assert call(request, 1, b"new", 30, 2) == ("conflict",)
    assert call(reserve_line, 1, b"last", 20, 1) == ("line_pending",)
    assert call(decide_return, refused) == "duplicate"
    assert call(decide_return, replace(refused, outcome="ACCEPTED")) == CHECK
    yes = Receipt(1, b"new", 20, 2, b"recv-2", "ACCEPTED")
    for invalid in [dict(line=30), dict(payment=99), dict(quantity=1), dict(token=b""),
                    dict(token=b"x"*65), dict(outcome="UNKNOWN"), dict(token=refused.token)]:
        assert call(decide_return, replace(yes, **invalid)) == CHECK
    unchanged()
    print("PASS refused=0 units, original receipt replay and mismatches leave new return pending")

    class Abort(Exception):
        pass

    try:
        with transaction(cfg) as cur:
            assert decide_return(cur, yes) == "applied"
            assert return_counts(cur, 1, 20) == (2, 0)
            unchanged()
            raise Abort()
    except Abort:
        pass
    unchanged()
    no = replace(yes, token=b"recv-3", outcome="REFUSED")
    assert clash(cfg, obs, lambda c: decide_return(c, yes),
                 lambda c: decide_return(c, no), unchanged) == ("applied", CHECK)
    assert call(decide_return, yes) == "duplicate"
    assert call(decide_return, replace(yes, token=b"replacement")) == CHECK
    assert call(reserve_line, 1, b"new", 20, 2) == ("replay", "ACCEPTED", None, 0)
    assert call(enqueue, 1, b"new", 1) == ("conflict",)
    assert request_row(obs, 1, b"new") is None and request_row(obs, 1, b"old") is None
    obs.execute("SELECT COUNT(*) FROM refund_dispatch")
    assert obs.fetchone() == (0,)
    assert return_counts(obs, 1, 20) == (2, 0) and totals(obs, 1) == (999, 0)
    print("PASS rollback then competing decisions: accepted=2 once, held=999, zero cash tasks=0")

    # A separate payment-level request temporarily holds the last cent. The accepted
    # return must survive the denial without leaving an orphan claim or a cash request.
    prior = call(reserve, 1, b"prior", 1)
    assert prior == ("created", "HELD", b"p1-prior")
    assert call(note_unknown, 1, b"prior")
    assert call(reserve_line, 1, b"last", 20, 1) == ("over_budget",)
    assert request_row(obs, 1, b"last") is None
    obs.execute("SELECT COUNT(*) FROM refund_line_claim WHERE payment_id=1 AND request_key='last'")
    assert obs.fetchone() == (0,)
    assert return_counts(obs, 1, 20) == (2, 0) and totals(obs, 1) == (1000, 0)
    rejected = Evidence(b"fixture-trade-1", "CNY", prior[2], 1, "REJECTED")
    assert call(apply_evidence, 1, b"prior", rejected) == "applied"
    print("PASS unknown 999+1 blocks last cent; no orphan claim; prior rejection releases 1")

    # Count accepted units even with the opt-in switched off for subsequent requests.
    last = call(reserve_line, 1, b"last", 20, 1)
    assert last == ("created", "HELD", b"p1-last", 1)
    assert totals(obs, 1) == (1000, 0)
    assert call(request, 1, b"again", 20, 1) == ("line_pending",)
    assert call(reserve, 1, b"excess", 1) == ("over_budget",)
    paid = Evidence(b"fixture-trade-1", "CNY", last[2], 1, "SUCCEEDED")
    optimized_settlement(cfg)
    observed = request_row(obs, 1, b"last")
    print("observer last", observed, "held/refunded", totals(obs, 1))
    assert observed == (1, "SUCCEEDED", b"p1-last")
    assert call(apply_evidence, 1, b"last", paid) == "duplicate"
    assert call(request, 1, b"again", 20, 1) == ("over_quantity",)
    assert totals(obs, 1) == (999, 1)
    assert call(apply_evidence, 1, b"other", replace(paid, amount=999, provider_ref=b[2])) == "applied"
    assert totals(obs, 1) == (0, 1000)
    print("PASS last unit=1 cent; other unknown=999; both settled=1000; extra unit/cent refused")


def mixed_line_tests(cfg, obs):
    def call(fn, *args):
        return perform(cfg, fn, *args)

    # Payment 2: five units for two cents. First three refund one cent in cash.
    first = call(request, 2, b"cash", 20, 3)
    assert first == ("created", "HELD", b"p2-cash", 1)
    done = Evidence(b"fixture-trade-2", "CNY", first[2], 1, "SUCCEEDED")
    assert call(apply_evidence, 2, b"cash", done) == "applied"

    def no_return():
        assert find_return(obs, 2, b"fourth") is None

    assert clash(cfg, obs, lambda c: request(c, 2, b"fourth", 20, 1),
                 lambda c: enqueue(c, 2, b"fourth", 1), no_return) == (AWAITING, ("conflict",))
    fourth = Receipt(2, b"fourth", 20, 1, b"recv-2", "ACCEPTED")
    assert call(decide_return, fourth) == CHECK  # token consumed by payment 1
    assert return_counts(obs, 2, 20) == (0, 1)
    assert call(decide_return, replace(fourth, token=b"recv-4")) == "applied"
    assert call(request, 2, b"fifth", 20, 1) == ("created", "HELD", b"p2-fifth", 1)
    assert call(apply_evidence, 2, b"fifth", replace(done, provider_ref=b"p2-fifth")) == "applied"
    assert totals(obs, 2) == (0, 2)
    assert call(request, 2, b"sixth", 20, 1) == ("over_quantity",)
    print("PASS cash/return/cash=1/0/1; concurrent dispatch blocked; cross-payment receipt refused")


AUDIT = """SELECT z.payment_id,z.line_id,z.request_key,z.quantity,z.state,
       COUNT(r.request_key) AS cash_rows,COUNT(d.request_key) AS tasks
FROM zero_cash_return z
LEFT JOIN refund_request r USING(payment_id,request_key)
LEFT JOIN refund_dispatch d USING(payment_id,request_key)
GROUP BY z.payment_id,z.line_id,z.request_key,z.quantity,z.state
ORDER BY z.payment_id,z.request_key"""


def run(config):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("CREATE DATABASE refund_zero_lab")
    cfg = dict(config, database="refund_zero_lab")
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as obs:
        for name in ("schema.sql", "line-schema.sql", "dispatch-schema.sql"):
            for ddl in (HERE / name).read_text().split(";"):
                if ddl.strip():
                    obs.execute(ddl)
        perform(cfg, save_snapshot, 1, 1000, ((20, 3, 301, 300, 0, 1), (30, 1, 999, 0, 0, 999)))
        perform(cfg, save_snapshot, 2, 2, ((20, 5, 2, 0, 0, 2),))
        decision_tests(cfg, obs)
        mixed_line_tests(cfg, obs)
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as cur:
        cur.execute(AUDIT)
        rows = cur.fetchall()
        assert rows == ((1, 20, b"new", 2, "ACCEPTED", 0, 0),
                        (1, 20, b"old", 2, "REFUSED", 0, 0),
                        (2, 20, b"fourth", 1, "ACCEPTED", 0, 0))
        print("PASS audit", rows)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("requires assertions enabled")
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    with isolated_mysql() as config:
        run_lab.run(config, None, expected_version=VERSION)
        line_allocation.run(config, None, expected_version=VERSION)
        dispatch_recovery.run(config, None, expected_version=VERSION)
        run(config)
