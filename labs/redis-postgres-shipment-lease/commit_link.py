"""Interrupt only the synthetic shipment writer's loopback PostgreSQL connection."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import select
import socket
import subprocess
from time import monotonic
from uuid import uuid4

import psycopg

from run_lab import GROUP, STREAM, claim_current, durable_receipt, write_current
from worker_exit import job_state, recover, wait_for


@contextmanager
def proxy(binary, work, port):
    host = "127.0.0.1"
    name = uuid4().hex
    config = work / f"{name}.json"
    upstream = f"{host}:{port}"
    config.write_text(json.dumps([dict(name=name, listen=f"{host}:0",
                                       upstream=upstream, enabled=True)]))
    with socket.socket() as reservation:
        reservation.bind((host, 0))
        api = reservation.getsockname()[1]

    def request(toxic=None):
        with closing(HTTPConnection(host, api, timeout=2)) as http:
            path = f"/proxies/{name}"
            if toxic:
                http.request("POST", path + "/toxics", json.dumps(toxic),
                             {"Content-Type": "application/json"})
            else:
                http.request("GET", path)
            response = http.getresponse()
            assert response.status in (200, 201), response.status
            return json.loads(response.read())

    def cut(direction):
        rule = request(dict(name="cut", type="timeout", stream=direction,
                            toxicity=1, attributes={"timeout": 0}))
        assert rule["stream"] == direction and rule["attributes"]["timeout"] == 0

    proc = subprocess.Popen([str(binary), "-host", host, "-port", str(api),
                             "-config", str(config)], cwd=work,
                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        def ready():
            if proc.poll() is not None:
                raise RuntimeError("local proxy stopped during startup")
            try:
                return request()["name"] == name
            except ConnectionRefusedError:
                return False

        wait_for(ready, "proxy startup")
        route = request()
        address, listener = route["listen"].rsplit(":", 1)
        assert address == host and int(listener) > 0 and route["upstream"] == upstream
        print(f"owned toxiproxy pid={proc.pid} api={api} listener={listener}")
        yield int(listener), cut
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(3)


def interrupt(opts, panel, stream, binary, work, task, direction):
    panel.execute("INSERT INTO job(id,priority) VALUES (%s,5)", (task,))
    old = stream.fresh("source", task)
    with proxy(binary, work, opts["port"]) as (port, cut):
        with closing(psycopg.connect(**dict(opts, port=port), autocommit=True)) as db:
            backend = db.info.backend_pid
            db.execute("BEGIN")
            assert db.execute("COMMIT").statusmessage == "COMMIT"
            ticket = claim_current(db, task, seconds=5)
            assert ticket == (task, 1)
            db.execute("BEGIN")
            assert write_current(db, ticket, 12)
            assert durable_receipt(db, task) == (1, 12)
            assert durable_receipt(panel, task) is None
            cut(direction)
            pg = db.pgconn
            pg.send_query(b"COMMIT")
            deadline = monotonic() + 2
            while True:
                result = pg.flush()
                if result == 0:
                    break
                left = deadline - monotonic()
                assert result == 1 and left > 0 and select.select([], [pg.socket], [], left)[1]

            def stage():
                return panel.execute("""
                    SELECT state,query='COMMIT' FROM pg_stat_activity WHERE pid=%s
                """, (backend,)).fetchone()

            expected = ("idle", True) if direction == "downstream" else ("idle in transaction", False)
            wait_for(lambda: stage() == expected, "unexpected COMMIT boundary", timeout=2)
            # Read available input, then give the writer a bounded wait for a reply.
            pg.consume_input()
            assert pg.is_busy() and not select.select([pg.socket], [], [], .25)[0]
            pg.consume_input()
            assert pg.is_busy() and stage() == expected
            observed = job_state(panel, task)
            assert stream.token(old[0], old[1], 1, task) == old
    wait_for(lambda: stage() is None, "writer session still open")
    assert job_state(panel, task) == observed
    return old, observed


def verify_link(opts, panel, stream, binary, work):
    for task, direction in (("SHIP-48", "upstream"), ("SHIP-49", "downstream")):
        old, state = interrupt(opts, panel, stream, binary, work, task, direction)
        active = stream.reclaim(old, "rescue", task, 2)
        assert stream.guarded_ack(old) == 0
        assert stream.token(old[0], "rescue", 2, task) == active
        with psycopg.connect(**opts, autocommit=True) as writer:
            if direction == "upstream":
                assert state[:4] == ("RUNNING", 1, None, None)
                assert recover(writer, panel, stream, active, 12) == ("pending", 0)
                wait_for(lambda: panel.execute("""
                    SELECT lease_until <= clock_timestamp() FROM job WHERE id=%s
                """, (task,)).fetchone() == (True,), "lease still live")
                assert recover(writer, panel, stream, active, 12) == ("written", 1)
                assert job_state(panel, task)[:4] == ("DONE", 2, 2, 12)
                print("PASS upstream: no COMMIT reply, no receipt, early ACK=0, expired -> DONE/2 ACK=1")
            else:
                assert state[:4] == ("DONE", 1, 1, 12)
                assert recover(writer, panel, stream, active, 99) == ("conflict", 0)
                assert recover(writer, panel, stream, active, 12) == ("reused", 1)
                assert job_state(panel, task) == state
                print("PASS downstream: no COMMIT reply, DONE/1 visible, conflict ACK=0, reused ACK=1")
            final = job_state(panel, task)
            assert recover(writer, panel, stream, active, 12) == ("reused", 0)
            assert job_state(panel, task) == final and stream.pending(old[0]) == []
    assert panel.execute("""
        SELECT task_id,epoch,units FROM shipment_receipt
        WHERE task_id IN ('SHIP-48','SHIP-49') ORDER BY task_id
    """).fetchall() == [("SHIP-48", 2, 12), ("SHIP-49", 1, 12)]
    assert stream("XPENDING", STREAM, GROUP)[0] == 0
    print("PASS link: stale and repeated ACK=0, 2 receipts/24 units, pending=0")
