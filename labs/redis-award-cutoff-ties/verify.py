"""Run a throwaway real Redis and compare top-N and cutoff-tie policies."""
from cutoff import preview
from approval import approve, initialize, pay, pay_from_archive, publish, receipt

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from contextlib import closing
import sqlite3
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

server, cli = (str(Path(p).resolve()) for p in sys.argv[1:])

def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f"{actual!r} != {expected!r}")

def interrupted(*_):
    raise SystemExit(143)

signal.signal(signal.SIGTERM, interrupted)
with TemporaryDirectory(prefix="redis-award-cutoff-") as folder:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    def redis(*args, raw=False):
        output = subprocess.check_output(
            [cli, "-3", "-e", "-h", "127.0.0.1", "-p", str(port),
             "--raw" if raw else "--json", *args], encoding="utf-8",
            stderr=subprocess.PIPE, timeout=3)
        return output if raw else json.loads(output)

    with (Path(folder) / "server.log").open("w+", encoding="utf-8") as log:
        proc = subprocess.Popen(
            [server, "--bind", "127.0.0.1", "--port", str(port),
             "--protected-mode", "yes", "--save", "", "--appendonly", "no",
             "--dir", folder, "--daemonize", "no"], stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 8
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    info = redis("INFO", "server", raw=True).splitlines()
                    if f"process_id:{proc.pid}" in info:
                        print(next(s for s in info if s.startswith("redis_version:")))
                        break
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    pass
                time.sleep(0.06)
            else:
                log.seek(0)
                raise RuntimeError(f"test Redis did not start or wrong PID:\n{log.read()}")

            key = "lab:closed-award:2026-12:v1"
            equal(redis("ZADD", key, "150", "31", "140", "22", "130", "20",
                        "120", "18", "100", "9", "100", "10", "90", "1"), 7)
            top = redis("ZRANGE", key, "0", "4", "REV", "WITHSCORES")
            equal(top, [["31", 150], ["22", 140], ["20", 130], ["18", 120], ["9", 100]])
            equal(redis("ZREVRANK", key, "9"), 4)
            equal(redis("ZREVRANK", key, "10"), 5)
            cutoff = top[-1][1]
            included = redis("ZRANGE", key, "+inf", str(cutoff), "BYSCORE", "REV", "WITHSCORES")
            equal(included, top + [["10", 100]])

            def winners_with_scores_tied(rows):
                ranked = []
                rank, prior = 0, None
                for offset, (member, score) in enumerate(rows, 1):
                    if prior != score:
                        rank, prior = offset, score
                    ranked.append((member, rank))
                return ranked

            ranks = winners_with_scores_tied(included)
            equal(ranks[-2:], [("9", 5), ("10", 5)])
            numeric_top = sorted(included, key=lambda row: (-row[1], -int(row[0])))[:5]
            equal(numeric_top[-1], ["10", 100])
            equal([row[0] for row in included].count("1"), 0)
            print(f"raw_top5={','.join(member for member, _ in top)} cutoff={cutoff}")
            print(f"include_ties={','.join(f'{member}:{rank}' for member, rank in ranks)}")
            print(f"numeric_id_desc_top5={','.join(member for member, _ in numeric_top)}")

            # 4 leaders, 107 tied at the boundary and one below it.
            large = key + ":paged"
            tied = {f"T{i:03d}" for i in range(107)}
            entries = ["140", "A", "130", "B", "120", "C", "110", "D", "99", "Z"]
            for member in sorted(tied):
                entries.extend(["100", member])
            equal(redis("ZADD", large, *entries), 112)

            def read(budget, size=16):
                return preview(redis, large, expected=112, seats=5, budget=budget, page_size=size)

            def reject(budget, message):
                try:
                    read(budget)
                except ValueError as error:
                    equal(str(error), message)
                else:
                    raise AssertionError("incomplete or over-budget preview accepted")

            reject(110, "need 111 awards, budget 110")
            winners = read(111)
            equal(winners[:4], list(zip("ABCD", range(1, 5))))
            equal(len(winners), 111)
            equal(set(winners[4:]), {(member, 5) for member in tied})
            equal(read(111, 37), winners)
            print("page=16 pages=7 winners=111 rank5=107 budget110=blocked page37=same")
            equal(redis("ZREM", large, "Z"), 1)
            reject(111, "snapshot count mismatch")
            equal(redis("ZADD", large, "99", "Z"), 1)
            equal(read(111), winners)
            print("missing_nonwinner=blocked restored=identical")

            # Independent closing record, including the member below the cutoff.
            frozen = dict(A=140, B=130, C=120, D=110, Z=99)
            frozen.update({f"T{i:03d}": 100 for i in range(107)})
            path = Path(folder) / "review.sqlite"
            initialize(path)
            decision = dict(round_id="tenant7:dec:1", request="req1", reviewer="ops1",
                            key=large, frozen=frozen, reviewed=winners,
                            seats=5, budget=111, page_size=16, local_points=True)

            def blocked(reason, **changes):
                try:
                    approve(path, redis, **(decision | changes))
                except ValueError as exc:
                    equal(str(exc), reason)
                else:
                    raise AssertionError("invalid approval accepted")

            blocked("review mismatch", reviewed=winners[:-1])
            equal(redis("ZADD", large, "98", "Z"), 0)
            blocked("score mismatch")
            equal(receipt(path, decision["round_id"]), None)
            equal(redis("ZADD", large, "99", "Z"), 0)
            # Both requests must reach Redis before either can write a receipt.
            barrier = Barrier(2, timeout=10)

            def compete(request):
                def synchronized(*parts):
                    if parts[0] == "ZCOUNT":
                        barrier.wait()
                    return redis(*parts)

                attempt = dict(decision, request=request)
                try:
                    return approve(path, synchronized, **attempt)
                except ValueError as exc:
                    return str(exc)

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(compete, ["req1", "req2"]))
            equal(sorted(results), ["approved", "decision conflict"])
            decision["request"] = ["req1", "req2"][results.index("approved")]
            print("concurrent=1 approved, 1 conflict")
            # Build from the independent close and accepted request, before deleting Redis.
            original = dict(policy="ties-v1", key=large, seats=5, budget=111,
                            scores=sorted(frozen.items(), key=lambda p: (p[1], p[0]), reverse=True),
                            winners=winners, reward="local-100-v1")
            archive = Path(folder) / "approved.json"
            envelope = ["award-v1", decision["round_id"], decision["request"], "ops1", original]
            archive.write_bytes(json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode())
            # Existing eligibility-only approvals must never opt in implicitly.
            legacy = Path(folder) / "eligibility-only.sqlite"
            initialize(legacy)
            old = dict(decision, local_points=False)
            equal(approve(legacy, redis, **old), "approved")
            equal(publish(legacy, old["round_id"], old["request"]), "published")
            try:
                pay(legacy, old["round_id"], old["request"])
            except ValueError as exc:
                equal(str(exc), "points not approved")
            else:
                raise AssertionError("legacy decision funded")

            equal(redis("DEL", large), 1)
            equal(approve(path, redis, **(decision | {"page_size": 37})), "replay")
            blocked("decision conflict", request="req3")
            blocked("decision conflict", budget=112)
            blocked("decision conflict", local_points=False)
            request, reviewer, payload = receipt(path, decision["round_id"])
            equal((request, reviewer), (decision["request"], "ops1"))
            equal(json.loads(payload)["winners"], [list(pair) for pair in winners])
            print("partial_review=blocked changed_loser_score=blocked before=0")
            print("approved=111 cache_deleted=replay request_or_budget_change=blocked")

            # Redis has already been deleted. Resume using only the approved IDs.
            round_id = decision["round_id"]

            def refuses(rid, req, message):
                try:
                    publish(path, rid, req)
                except ValueError as exc:
                    equal(str(exc), message)
                else:
                    raise AssertionError("unexpected publication")

            refuses(round_id, "req3", "matching approval required")
            refuses("different", request, "matching approval required")
            crash = """
import os, sys
from approval import publish
publish(*sys.argv[1:], after_seat=lambda n: os._exit(73) if n == 51 else None)
"""
            child = subprocess.run([sys.executable, "-B", "-c", crash, str(path), round_id, request],
                                   cwd=Path(__file__).resolve().parent, timeout=10)
            equal(child.returncode, 73)

            def deny_pay(reason, req=request):
                try:
                    pay(path, round_id, req)
                except ValueError as exc:
                    equal(str(exc), reason)
                else:
                    raise AssertionError("unexpected credit")

            deny_pay("matching publication required")
            def state():
                with closing(sqlite3.connect(path)) as db:
                    return tuple(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                                 for table in ("approval", "publication", "eligibility"))

            equal(state(), (1, 0, 0))
            print("exit73 after seat 51: approval=1 publication=0 eligibility=0")
            # Simulate a broken recovery that drops one tied member.
            damaged = json.loads(payload)
            damaged["winners"].pop()
            short = json.dumps(damaged, separators=(",", ":"))

            def replace_payload(value, published=False):
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("UPDATE approval SET payload=? WHERE round_id=?", (value, round_id))
                    if published:
                        db.execute("UPDATE publication SET payload=? WHERE round_id=?", (value, round_id))
                        if value == short:
                            db.execute("DELETE FROM eligibility WHERE round_id=? AND seat=111", (round_id,))
                        else:
                            db.execute("INSERT INTO eligibility VALUES(?,?,?,?)",
                                       (round_id, 111, *winners[-1]))

            bad_rank = json.loads(payload)
            bad_rank["winners"][0][1] = True
            replace_payload(json.dumps(bad_rank))
            refuses(round_id, request, "invalid frozen decision")
            replace_payload(short)
            refuses(round_id, request, "invalid frozen decision")
            equal(state(), (1, 0, 0))
            replace_payload(payload)
            start = Barrier(2, timeout=10)

            def resume(_):
                start.wait()
                return publish(path, round_id, request)

            with ThreadPoolExecutor(max_workers=2) as pool:
                equal(sorted(pool.map(resume, range(2))), ["published", "replay"])
            equal(publish(path, round_id, request), "replay")
            equal(state(), (1, 1, 111))
            deny_pay("matching publication required", "wrong")
            replace_payload(short, published=True)
            equal(state(), (1, 1, 110))
            deny_pay("invalid frozen decision")
            with closing(sqlite3.connect(path)) as db:
                equal(db.execute("SELECT count(*) FROM payout").fetchone(), (0,))
                equal(db.execute("SELECT count(*) FROM credit").fetchone(), (0,))
            replace_payload(payload, published=True)
            equal(publish(path, round_id, request), "replay")
            print("missing tied member: publish blocked, matching 110 rows blocked, credits=0")
            # Lower the final tied score below Z. All local copies now agree on 110.
            restored = json.loads(payload)
            last, score = restored["scores"].pop(-2)
            equal((last, score), (winners[-1][0], 100))
            restored["scores"].append([last, 98])
            restored["winners"].pop()
            stale = json.dumps(restored, separators=(",", ":"))
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE approval SET payload=? WHERE round_id=?", (stale, round_id))
                db.execute("UPDATE publication SET payload=? WHERE round_id=?", (stale, round_id))
                db.execute("DELETE FROM eligibility WHERE round_id=? AND seat=111", (round_id,))
            copy = Path(folder) / "local-only.sqlite"
            with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(copy)) as other:
                db.backup(other)
                equal(pay(copy, round_id, request), "paid")
                equal(other.execute("SELECT count(*) FROM credit").fetchone(), (110,))

            def reject_archive(blob, reason="approval archive mismatch"):
                try:
                    pay_from_archive(path, round_id, request, blob)
                except ValueError as exc:
                    equal(str(exc), reason)
                else:
                    raise AssertionError("unverified payout")

            reject_archive(archive.read_bytes())
            with closing(sqlite3.connect(path)) as db:
                equal(db.execute("SELECT count(*) FROM payout").fetchone(), (0,))
                equal(db.execute("SELECT count(*) FROM credit").fetchone(), (0,))
            replace_payload(payload, published=True)
            reject_archive(None, "approval archive required")
            reject_archive(archive.read_bytes().replace(b'ops1', b'ops2'))
            print("coherent rollback: local-only=110 archived=blocked credits=0")
            credit_crash = """
import os, sys
from pathlib import Path
from approval import pay_from_archive
pay_from_archive(*sys.argv[1:4], Path(sys.argv[4]).read_bytes(), after_credit=lambda n: os._exit(74) if n == 57 else None)
"""
            child = subprocess.run([sys.executable, "-B", "-c", credit_crash, str(path), round_id, request, str(archive)],
                                   cwd=Path(__file__).resolve().parent, timeout=10)
            equal(child.returncode, 74)
            with closing(sqlite3.connect(path)) as db:
                equal(db.execute("SELECT count(*) FROM payout").fetchone(), (0,))
                equal(db.execute("SELECT count(*) FROM credit").fetchone(), (0,))

            ready = Barrier(2, timeout=10)

            def retry_payment(_):
                ready.wait()
                return pay_from_archive(path, round_id, request, archive.read_bytes())

            with ThreadPoolExecutor(max_workers=2) as pool:
                equal(sorted(pool.map(retry_payment, range(2))), ["paid", "replay"])
            equal(pay_from_archive(path, round_id, request, archive.read_bytes()), "replay")
            reject_archive(archive.read_bytes().replace(b'tenant7:', b'tenant8:'))
            print("archived recovery: 111 paid once, wrong round replay blocked")
            with closing(sqlite3.connect(path)) as db:
                equal(db.execute("SELECT count(*) FROM payout").fetchone(), (1,))
                equal(db.execute("SELECT count(*), sum(points) FROM credit").fetchone(), (111, 11100))
                equal(dict(db.execute("SELECT member, total FROM earned")), {m: 100 for m, _ in winners})
                try:
                    with db:
                        db.execute("DELETE FROM credit WHERE seat=1")
                except sqlite3.IntegrityError as exc:
                    equal(str(exc), "immutable credit")
                else:
                    raise AssertionError("credit deleted")
                actual = db.execute("SELECT member, rank FROM eligibility ORDER BY seat").fetchall()
                equal(actual, winners)
                with db:
                    db.execute("UPDATE eligibility SET rank=6 WHERE seat=51")
            equal(state(), (1, 1, 111))
            refuses(round_id, request, "publication mismatch")
            print("concurrent=published+replay seats=111 rank5=107 changed_rank=blocked")
            deny_pay("eligibility mismatch")
            print("eligibility_only=blocked exit74 after credit 57: payout=0 credits=0")
            print("paid+replay members=111 each=100 total=11100 delete=blocked rank_change=blocked")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
