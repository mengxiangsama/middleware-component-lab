"""One local Redis pair, three Sentinels and real HTTP session checks."""
import argparse
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
import secrets
import signal
import socket
import sqlite3
import subprocess
import tempfile
import time

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from redis.sentinel import Sentinel

import app
from active_sessions import ActiveSessions
from verify import endpoint, request, require, stop

HOST = "127.0.0.1"
SERVICE = "lab-sessions"


def wait_for(description, predicate, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if predicate():
                return
        except (redis.ConnectionError, redis.TimeoutError):
            pass
        time.sleep(0.1)
    raise TimeoutError(description)


@contextmanager
def node(binary, root, name, *, primary=None, sentinel=False, quorum=2):
    directory = root / name
    directory.mkdir()
    with socket.socket() as reservation:
        reservation.bind((HOST, 0))
        port = reservation.getsockname()[1]
    config = [f"bind {HOST}", f"port {port}", "protected-mode yes", "dir .", "daemonize no"]
    if sentinel:
        config.extend([f"sentinel monitor {SERVICE} {HOST} {primary} {quorum}",
                       f"sentinel down-after-milliseconds {SERVICE} 3000",
                       f"sentinel failover-timeout {SERVICE} 15000"])
    else:
        config.extend(['save ""', "appendonly no", "repl-diskless-sync-delay 0"])
        if primary:
            config.append(f"replicaof {HOST} {primary}")
    (directory / "server.conf").write_text("\n".join(config) + "\n", encoding="utf-8")
    with configured_node(binary, directory, name, port, sentinel=sentinel) as running:
        yield running


@contextmanager
def configured_node(binary, directory, name, port, *, sentinel):
    """Start from the existing configuration, including the saved Sentinel ID and peers."""
    cmd = [str(binary), "server.conf"] + (["--sentinel"] if sentinel else [])
    with closing(app.client(port)) as client, (directory / "node.log").open("a") as log:
        child = subprocess.Popen(cmd, cwd=directory, stdout=log, stderr=subprocess.STDOUT)
        try:
            def owned():
                require(child.poll() is None, f"{name} exited on startup")
                info = client.info("server")
                require(info["process_id"] == child.pid, f"{name}: port owner mismatch")
                require(info["redis_mode"] == ("sentinel" if sentinel else "standalone"),
                        f"{name}: wrong server mode")
                return True

            wait_for(name, owned, timeout=8)
            print(f"Owned {name} pid={child.pid} loopback={port}")
            yield child, client, port
        finally:
            stop(child)


def attach(stack, ports, credentials, ledger):
    options = dict(socket_timeout=0.3, socket_connect_timeout=0.3,
                   retry=Retry(NoBackoff(), 0), decode_responses=True)
    manager = Sentinel([(HOST, port) for port in ports], sentinel_kwargs=options, **options)
    for sentinel in manager.sentinels:
        stack.callback(sentinel.close)
    store = manager.master_for(SERVICE)
    stack.callback(store.connection_pool.disconnect)
    port = stack.enter_context(endpoint(None, credentials, ledger, store=store))
    return port, store


def exercise(root, primary, replica, sentinels, plain, guarded, credentials, ledger):
    original, writer, old_port = primary
    standby, reader, new_port = replica
    plain_port, plain_store = plain
    checked_port, checked_store = guarded

    def ready():
        if reader.info("replication")["master_link_status"] != "up":
            return False
        for _, observer, _ in sentinels:
            state = observer.sentinel_master(SERVICE)
            replicas = observer.sentinel_slaves(SERVICE)
            if not (int(state["num-other-sentinels"]) == 2 and int(state["port"]) == old_port
                    and len(replicas) == 1 and int(replicas[0]["port"]) == new_port
                    and not replicas[0]["is_disconnected"] and replicas[0]["runid"]):
                return False
        return True

    def login(port):
        status, data = request(port, "POST", "/login", payload=credentials)
        require(status == 200 and data.get("token"), "login failed")
        return data["token"]

    def check(port, token, expected, *, logout=False):
        method, path = ("POST", "/logout") if logout else ("GET", "/me")
        status, data = request(port, method, path, token)
        require(status == expected, f"{path}: expected {expected}, got {status}")
        if status == 200:
            require(data == {"user": credentials["username"]}, "wrong account")
        if status == 503:
            error = "logout_unconfirmed" if logout else "session_store_unavailable"
            require(data == {"error": error, "retry": True}, "ambiguous error mapping")

    wait_for("replica and Sentinel peer discovery", ready)
    print("Topology: 3 Sentinels, quorum 2, one primary and one replica")
    synced = login(plain_port)
    synced_key = app.session_key(synced)
    wait_for("control login replicated", lambda: reader.get(synced_key) == credentials["username"])
    check(plain_port, synced, 204, logout=True)
    wait_for("control deletion replicated", lambda: reader.get(synced_key) is None)
    baseline = login(plain_port)
    revoked, other, retry = (login(checked_port) for _ in range(3))
    plain_key = app.session_key(baseline)
    revoked_key, other_key, retry_key = (app.session_key(t, guarded=True) for t in (revoked, other, retry))
    keys = [plain_key, revoked_key, other_key, retry_key]
    user = credentials["username"]
    wait_for("all four sessions on replica", lambda: reader.mget(keys) == [user] * 4)
    require(all(ledger.allows(k, user) for k in keys[1:]), "missing active sessions")
    check(plain_port, baseline, 200)
    check(checked_port, revoked, 200)
    check(checked_port, other, 200)

    # Leave two voters alive and keep all three addresses in both clients.
    stop(sentinels[0][0])
    voters = sentinels[1:]
    # redis-py 5.2.1's CKQUORUM callback expects the exact string "OK".
    # Redis 7.4.12 returns "OK <count> usable Sentinels..." instead.
    def majority():
        answers = [s.execute_command("SENTINEL", "CKQUORUM", SERVICE) for _, s, _ in voters]
        return all(answer.startswith("OK 2 usable Sentinels") for answer in answers)

    wait_for("two surviving voters", majority)
    print("First Sentinel stopped; both survivors report OK 2 usable Sentinels")

    # Only our isolated pair. Close the existing link *before* either DEL.
    # A paused replica alone can still have the writes queued in its socket.
    require(reader.info("server")["process_id"] == standby.pid, "replica changed")
    require(writer.info("server")["process_id"] == original.pid, "primary changed")
    try:
        standby.send_signal(signal.SIGSTOP)
        require(writer.execute_command("CLIENT KILL", "TYPE", "REPLICA") == 1, "wrong replica count")
        require(writer.info("replication")["connected_slaves"] == 0, "replication was not cut")
        check(plain_port, baseline, 204, logout=True)
        check(checked_port, revoked, 204, logout=True)
        check(plain_port, baseline, 401)
        check(checked_port, revoked, 401)
        late = login(checked_port)
        late_key = app.session_key(late, guarded=True)
        require(writer.mget(keys + [late_key]) == [None, None, user, user, user], "old primary state")
        require(not ledger.allows(revoked_key, user) and ledger.allows(late_key, user),
                "wrong independent session state")
        require(writer.info("replication")["connected_slaves"] == 0, "replica reconnected")
        print("Before crash: both logouts=204 then 401; new login=200 on disconnected primary")
        original.kill()
        original.wait(timeout=5)
    finally:
        if standby.poll() is None:
            standby.send_signal(signal.SIGCONT)

    check(checked_port, other, 503)
    check(checked_port, retry, 503, logout=True)
    require(not ledger.allows(retry_key, user), "unconfirmed logout still approved")
    print("No primary: /me=503, logout=503, local approval already removed")

    def promoted():
        return (reader.info("replication")["role"] == "master"
                and all(s.sentinel_get_master_addr_by_name(SERVICE) == (HOST, new_port)
                        for _, s, _ in voters))

    wait_for("automatic promotion and Sentinel agreement", promoted, timeout=40)
    require(reader.mget(keys + [late_key]) == [user, user, user, user, None], "expected stale replica")
    require(all(reader.ttl(k) > 0 for k in keys), "sessions expired before comparison")
    # The first request may still use a broken connection. Retry only a 503,
    # never a wrong authorization decision, without rebuilding either client.
    def recovered(port, token, expected):
        status, data = request(port, "GET", "/me", token)
        if status == 503 and data.get("retry"):
            return False
        require(status == expected, f"unexpected decision after promotion: {status}")
        if status == 200:
            require(data == {"user": user}, "wrong principal after promotion")
        return True

    wait_for("Redis-only HTTP reconnect", lambda: recovered(plain_port, baseline, 200))
    wait_for("checked HTTP reconnect", lambda: recovered(checked_port, revoked, 401))
    for store in (plain_store, checked_store):
        require(store.info("server")["process_id"] == standby.pid, "client did not switch")
    check(plain_port, synced, 401)
    check(checked_port, other, 200)
    check(checked_port, late, 401)
    check(checked_port, retry, 401)
    print("Promoted: replicated-delete=401 Redis-only=200 guarded=401 other-device=200")
    print("Lost-login=401 pending-logout=401")
    database = root / "active.sqlite"
    offline = root / "offline.sqlite"
    database.rename(offline)
    try:
        check(checked_port, other, 503)
        check(checked_port, revoked, 503)
        require(not database.exists(), "missing ledger silently recreated")
    finally:
        offline.rename(database)
    check(checked_port, revoked, 401)
    check(checked_port, other, 200)
    print("Missing ledger: both=503; restored: revoked=401 other-device=200")
    for _ in range(2):
        check(checked_port, retry, 204, logout=True)
    require(reader.get(retry_key) is None and reader.get(other_key) == user, "wrong cleanup scope")
    check(checked_port, other, 200)
    check(checked_port, login(checked_port), 200)
    print("Same-token retry=204,204 Redis key absent; other device and fresh login=200")


def run(binary):
    with tempfile.TemporaryDirectory(prefix="mcl-session-sentinel-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        primary = stack.enter_context(node(binary, root, "primary"))
        replica = stack.enter_context(node(binary, root, "replica", primary=primary[2]))
        sentinels = [stack.enter_context(node(binary, root, f"sentinel-{i}", primary=primary[2],
                                               sentinel=True)) for i in range(3)]
        print("Redis", primary[1].info("server")["redis_version"], "redis-py", redis.__version__,
              "SQLite", sqlite3.sqlite_version)
        ports = [s[2] for s in sentinels]
        credentials = {"username": "test-" + secrets.token_hex(6), "password": secrets.token_urlsafe(24)}
        ledger = ActiveSessions.create(root / "active.sqlite")
        plain = attach(stack, ports, credentials, None)
        guarded = attach(stack, ports, credentials, ledger)
        exercise(root, primary, replica, sentinels, plain, guarded, credentials, ledger)


if __name__ == "__main__":
    def interrupted(*_):
        raise SystemExit("verification interrupted; cleaning owned processes")

    for interrupt in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(interrupt, interrupted)
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-server", type=Path, required=True)
    run(parser.parse_args().redis_server.resolve())
