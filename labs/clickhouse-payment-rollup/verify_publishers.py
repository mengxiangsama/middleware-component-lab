"""Use real independent publisher processes and one ClickHouse HTTP instance."""
from contextlib import contextmanager
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

from coverage_manifest import Rejected
from publish_lock import publish_on_host
from rebuild import init, period, query, seal, table_id
from verify_server import Http, main as with_server, terminate

WINDOW = date(2026, 12, 17), date(2026, 12, 18)
DAY = "2026-12-17"
TIME = "2026-12-17 10:00:00"
REV = [(1, 1200, 1), (2, 1500, 1), (3, 1500, 0)]


def close_record(batch):
    instant = int(datetime.fromisoformat(TIME).replace(tzinfo=timezone.utc).timestamp())
    rows = [f"1:101:{rev}:{instant}:617070:7:{amount}:{included}"
            for rev, amount, included in REV[:batch]]
    return {"batch": batch, "days": [{
        "day": DAY, "closed": True, "rows": len(rows),
        "sha256": sha256("\n".join(sorted(rows)).encode()).hexdigest(),
    }]}


def child(port, lock, batch, stage, marker):
    def checkpoint(actual):
        if actual == stage:
            marker.write_text(actual)
            while True:
                time.sleep(1)
    try:
        print(publish_on_host(Http(port), lock, batch, manifest=close_record(batch),
                              checkpoint=checkpoint))
    except Rejected as exc:
        print("rejected:" + str(exc))


@contextmanager
def held(args, mark, expected):
    p = subprocess.Popen(args + [expected, str(mark)], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    try:
        end = time.monotonic() + 12
        while time.monotonic() < end:
            if p.poll() is not None:
                raise AssertionError(p.communicate()[0])
            if mark.is_file() and mark.read_text() == expected:
                break
            time.sleep(.025)
        else:
            raise TimeoutError("worker did not reach " + expected)
        yield
    finally:
        if p.poll() is None:
            p.kill()
        p.communicate(timeout=5)


def exercise(db, root):
    init(db, window=WINDOW)
    for i, (rev, amount, included) in enumerate(REV, 1):
        db.query(f"INSERT INTO pay.history VALUES (1,101,{rev},'{TIME}','app',7,{amount},{included})")
        seal(db, i)
    assert db.query("SELECT version()").strip() == "22.8.5.29"
    port = urlsplit(db.endpoint).port
    lock = root / "pay-release.lock"
    def command(batch):
        return [sys.executable, "-B", __file__, "child", str(port), str(lock), str(batch)]
    def run(batch):
        return subprocess.check_output(command(batch) + ["none", str(root / "unused")],
                                       timeout=14, text=True).strip()
    assert run(1) == "published" and period(db) == "1\t1200\t1"
    with held(command(2), root / "planned", "planned"):
        assert run(3) == "busy" and period(db) == "1\t1200\t1"
        assert query(db, "SELECT max(batch) FROM pay.plans") == "2"
    assert run(3) == "rejected:resolve pending or unknown release first"
    assert period(db) == "1\t1200\t1"
    assert run(2) == "published" and period(db) == "1\t1500\t1"
    print("Release 2 killed after plan: 1200 cents retained; newer worker busy then held; original completes at 1500.")
    with held(command(3), root / "exchanged", "exchanged"):
        assert period(db) == "0\t0\t0"
        assert run(1) == "busy"
        new_uuid = table_id(db, "live")
    assert run(3) == "active"
    assert run(1) == "stale" and run(2) == "stale"
    assert table_id(db, "live") == new_uuid and period(db) == "0\t0\t0"
    assert query(db, "SELECT count() FROM pay.plans") == "4"  # baseline + releases 1 to 3
    print("Release 3 killed after exchange: cancellation remains at zero; original replay and delayed earlier workers do not swap back.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("requires assertions")
    signal.signal(signal.SIGTERM, terminate)
    if sys.argv[1] == "child":
        child(int(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]), sys.argv[5], Path(sys.argv[6]))
    else:
        binary, root = map(lambda s: Path(s).resolve(), sys.argv[1:])
        with_server(binary, root / "server", exercise=lambda db: exercise(db, root))
