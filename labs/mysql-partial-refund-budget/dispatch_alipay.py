"""Real EasySDK on loopback and the real InnoDB budget; no live merchant."""
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
import signal
import subprocess
import sys

import pymysql

from dispatch_recovery import claim, enqueue, finish
from run_lab import Evidence, apply_evidence, perform, request_row, totals
from verify import interrupt, main

HERE = Path(__file__).resolve().parent
JAVA = HERE.parent / "alipay-easysdk-partial-refund" / "Verify.java"


@contextmanager
def adapter(jars):
    with subprocess.Popen(["java", "-cp", str(jars / "*"), str(JAVA), "--budget-bridge"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as sdk:
        def call(operation, order, ref, cents):
            sdk.stdin.write(f"{operation}\t{order}\t{ref.decode('ascii')}\t{cents}\n")
            sdk.stdin.flush()
            with DefaultSelector() as ready:
                ready.register(sdk.stdout, EVENT_READ)
                if not ready.select(timeout=22):
                    raise TimeoutError("EasySDK fixture did not answer")
                answer = sdk.stdout.readline()
                if not answer:
                    raise RuntimeError("EasySDK fixture stopped before returning evidence")
                return answer.rstrip("\n").split("\t")

        try:
            yield call
            sdk.stdin.close()
            if sdk.wait(timeout=8):
                raise RuntimeError("EasySDK fixture failed request signature or count checks")
        finally:
            if sdk.poll() is None:
                sdk.kill()
                sdk.wait()


def run(config, _data, jars):
    with closing(pymysql.connect(**config)) as admin, admin.cursor() as cur:
        cur.execute("SELECT VERSION()")
        assert cur.fetchone() == ("8.0.46",)
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()[1]
        cur.execute("CREATE DATABASE refund_dispatch_alipay_lab")
    cfg = dict(config, database="refund_dispatch_alipay_lab")
    # In production the merchant order, channel transaction, and currency are
    # loaded from the same captured payment + merchant context before any call.
    order = "LAB-ORDER-1"
    with closing(pymysql.connect(**cfg)) as db, db.cursor() as obs, adapter(jars) as call:
        for filename in ("schema.sql", "dispatch-schema.sql"):
            for ddl in filter(str.strip, (HERE / filename).read_text().split(";")):
                obs.execute(ddl)
        obs.execute("INSERT INTO captured_payment VALUES(1,'LAB-TRADE-1','CNY',9999)")
        # Establish a previously booked first refund, not part of the SDK traffic.
        assert perform(cfg, enqueue, 1, b"A", 6000) == ("created", "HELD", b"p1-A")
        assert perform(cfg, claim, 1, b"A", 90000) == ("send_original", 1, b"p1-A")
        assert perform(cfg, finish, 1, b"A", 1,
                       Evidence(b"LAB-TRADE-1", "CNY", b"p1-A", 6000, "SUCCEEDED")) == "done"
        assert totals(obs, 1) == (0, 6000)

        assert perform(cfg, enqueue, 1, b"B", 3999) == ("created", "HELD", b"p1-B")
        first = perform(cfg, claim, 1, b"B", 90000)
        assert first == ("send_original", 1, b"p1-B")
        amount, state, reference = request_row(obs, 1, b"B")
        assert (amount, state, reference) == (3999, "UNKNOWN", first[2])
        assert call("SEND", order, reference, amount) == ["AGGREGATE_ONLY", "99.99"]
        assert perform(cfg, finish, 1, b"B", first[1]) == "still_unknown"
        assert totals(obs, 1) == (3999, 6000)

        for rejected in ("BAD_SIGNATURE", "NO_MATCH", "NO_MATCH"):
            task = perform(cfg, claim, 1, b"B", 90000)
            assert task[0] == "query_original" and task[2] == reference
            assert call("QUERY", order, task[2], amount) == [rejected]
            assert perform(cfg, finish, 1, b"B", task[1]) == "still_unknown"
            assert request_row(obs, 1, b"B") == (3999, "UNKNOWN", reference)
            assert totals(obs, 1) == (3999, 6000)
            assert perform(cfg, enqueue, 1, b"C", 1) == ("over_budget",)

        task = perform(cfg, claim, 1, b"B", 90000)
        assert task == ("query_original", 5, reference)
        answer = call("QUERY", order, task[2], amount)
        assert answer == ["CONFIRMED", "LAB-TRADE-1", "p1-B", "3999"], answer
        # The fixture's captured payment is CNY only; this API call supplies no
        # independent currency field on which to base a cross-currency decision.
        evidence = Evidence(answer[1].encode("ascii"), "CNY", answer[2].encode("ascii"),
                            int(answer[3]), "SUCCEEDED")
        assert perform(cfg, finish, 1, b"B", first[1], evidence) == "stale"
        assert perform(cfg, finish, 1, b"B", task[1], evidence) == "done"
        assert perform(cfg, finish, 1, b"B", task[1], evidence) == "stale"
        assert perform(cfg, apply_evidence, 1, b"B", evidence) == "duplicate"
        assert perform(cfg, claim, 1, b"B", 90000) == ("nothing",)
        assert totals(obs, 1) == (0, 9999)
        obs.execute("SELECT provider_ref,amount_cent,state FROM refund_request ORDER BY provider_ref")
        assert obs.fetchall() == ((b"p1-A", 6000, "SUCCEEDED"), (b"p1-B", 3999, "SUCCEEDED"))
        print("SDK send: cumulative 99.99, but MySQL remains held 3999 / booked 6000")
        print("same-ref SDK queries: forged signature, first refund ref, 3998 all keep 3999 held")
        print("signed matching 3999: old worker rejected, replay unchanged, final booked 9999 (6000+3999)")


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    server, base, lib, jars = (Path(arg).resolve() for arg in sys.argv[1:])
    main(server, base, lib, exercise=partial(run, jars=jars))
