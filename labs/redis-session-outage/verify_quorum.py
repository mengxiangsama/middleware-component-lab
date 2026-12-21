"""Separate Sentinel's failure detection, election and actual HTTP availability."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import secrets
import signal
import sqlite3
import tempfile
import time

import redis

import app
from active_sessions import ActiveSessions
from verify import request, require, stop
from verify_sentinel import HOST, SERVICE, attach, configured_node, node, wait_for


def usable(observer, count):
    # Keep the full Redis reply. The redis-py 5.2.1 bool callback expects only "OK".
    try:
        answer = observer.execute_command("SENTINEL", "CKQUORUM", SERVICE)
    except redis.ResponseError as error:
        if str(error).startswith("NOQUORUM "):
            return False
        raise
    return answer.startswith(f"OK {count} usable Sentinels")


def alone(observer, quorum):
    try:
        observer.execute_command("SENTINEL", "CKQUORUM", SERVICE)
    except redis.ResponseError as error:
        answer = str(error)
        if not answer.startswith("NOQUORUM "):
            raise
        return (answer.startswith("NOQUORUM 1 usable Sentinels")
                and "majority" in answer and ("specified quorum" in answer) == (quorum == 2))
    return False


def exercise(binary, root, stack, quorum):
    primary, writer, old_port = stack.enter_context(node(binary, root, "primary"))
    standby, replica, new_port = stack.enter_context(node(binary, root, "replica", primary=old_port))
    voters = [stack.enter_context(node(binary, root, f"voter-{i}", primary=old_port,
                                      sentinel=True, quorum=quorum)) for i in range(3)]
    survivor = voters[0][1]
    print("Redis", writer.info("server")["redis_version"], "redis-py", redis.__version__,
          "SQLite", sqlite3.sqlite_version, "quorum", quorum)

    def ready():
        if replica.info("replication")["master_link_status"] != "up":
            return False
        for _, observer, _ in voters:
            state = observer.sentinel_master(SERVICE)
            copies = observer.sentinel_slaves(SERVICE)
            if not (int(state["num-other-sentinels"]) == 2 and int(state["quorum"]) == quorum
                    and int(state["port"]) == old_port and usable(observer, 3)
                    and len(copies) == 1 and int(copies[0]["port"]) == new_port
                    and not copies[0]["is_disconnected"] and copies[0]["runid"]):
                return False
        return True

    wait_for("three observers and one linked replica", ready)
    second, peer, peer_port = voters[1]
    old_id = peer.execute_command("SENTINEL", "MYID")
    require(peer.execute_command("SENTINEL", "FLUSHCONFIG") == "OK", "configuration not saved")
    stop(second)
    stop(voters[2][0])
    wait_for("one usable voter", lambda: alone(survivor, quorum))
    require(int(survivor.sentinel_master(SERVICE)["num-other-sentinels"]) == 2, "peer set changed")

    # Start the application only after quorum is gone: it has no cached primary connection.
    user = "test-" + secrets.token_hex(6)
    credentials = {"username": user, "password": secrets.token_urlsafe(24)}
    ledger = ActiveSessions.create(root / "active.sqlite")
    port, store = attach(stack, [v[2] for v in voters], credentials, ledger)

    def login():
        status, body = request(port, "POST", "/login", payload=credentials)
        require(status == 200 and body.get("token"), "login did not create a session")
        return body["token"]

    def session(token, expected, *, recovering=False):
        status, body = request(port, "GET", "/me", token)
        if recovering and status == 503 and body == {"error": "session_store_unavailable", "retry": True}:
            return False
        require(status == expected, f"/me expected {expected}, got {status}")
        require(body == ({"user": user} if status == 200 else {"error": "login_required"}),
                "wrong account or challenge")
        return True

    victim, other = login(), login()
    keys = [app.session_key(token, guarded=True) for token in (victim, other)]
    session(victim, 200)
    session(other, 200)
    require(store.info("server")["process_id"] == primary.pid, "wrong original primary")
    wait_for("both logins replicated", lambda: replica.mget(keys) == [user, user])
    require(alone(survivor, quorum), "quorum unexpectedly available")
    print(f"PASS q={quorum} NOQUORUM usable=1; fresh client login=200 /me=200; both sessions copied")

    def unavailable(path, token=None):
        method = "GET" if path == "/me" else "POST"
        status, body = request(port, method, path, token, credentials if path == "/login" else None)
        error = "logout_unconfirmed" if path == "/logout" else "session_store_unavailable"
        require(status == 503 and body == {"error": error, "retry": True}, f"wrong {path} outage result")

    stop(primary)
    wait_for("primary marked down", lambda: survivor.sentinel_master(SERVICE)["is_sdown"])
    unavailable("/login")
    unavailable("/me", other)
    unavailable("/logout", victim)
    require(not ledger.allows(keys[0], user) and ledger.allows(keys[1], user), "wrong local revocation")

    def no_promotion():
        state = survivor.sentinel_master(SERVICE)
        require(state["is_sdown"] and int(state["num-other-sentinels"]) == 2, "unexpected peer state")
        require(alone(survivor, quorum), "expected insufficient voters")
        require(survivor.sentinel_get_master_addr_by_name(SERVICE) == (HOST, old_port),
                "unexpected change of advertised primary")
        require(replica.info("replication")["role"] == "slave", "minority promoted the replica")
        require(replica.mget(keys) == [user, user], "unexpected changes to the replica")
        return state["is_odown"]

    if quorum == 2:
        # Observe multiple detection intervals, not just the immediate disconnect.
        until = time.monotonic() + 6
        while time.monotonic() < until:
            require(not no_promotion(), "one voter declared objective down at quorum 2")
            time.sleep(0.2)
        reason = "SDOWN only"
    else:
        # quorum=1 is a separate negative control, not a production recovery step.
        wait_for("objective down at quorum 1", no_promotion)
        log = root / "voter-0" / "node.log"

        def failed_election():
            require(no_promotion(), "expected objective down")
            return "-failover-abort-not-elected" in log.read_text()

        wait_for("election failed without a majority", failed_election, timeout=22)
        reason = "ODOWN, election aborted"
    unavailable("/me", other)
    print(f"PASS q={quorum} {reason}; replica=slave; login/me/logout=503/503/503")

    # Restart just the second voter with its saved peers and original identity.
    restarted, restored, _ = stack.enter_context(configured_node(
        binary, root / "voter-1", "restored-voter", peer_port, sentinel=True))
    require(restarted.pid != second.pid and restored.execute_command("SENTINEL", "MYID") == old_id,
            "expected a new process with the same Sentinel ID")

    def promoted():
        return (replica.info("replication")["role"] == "master"
                and all(usable(s, 2) and s.sentinel_get_master_addr_by_name(SERVICE) == (HOST, new_port)
                        for s in (survivor, restored)))

    wait_for("two voters agree on automatic promotion", promoted, timeout=55)
    require(replica.mget(keys) == [user, user] and all(replica.ttl(key) > 0 for key in keys),
            "both sessions must still exist before checking the local table")
    wait_for("client switched", lambda: session(victim, 401, recovering=True))
    require(store.info("server")["process_id"] == standby.pid, "client missed the new primary")
    session(other, 200)
    for _ in range(2):
        require(request(port, "POST", "/logout", victim) == (204, None), "logout retry failed")
    require(replica.mget(keys) == [None, user], "retry damaged a different session")
    session(other, 200)
    session(login(), 200)
    print(f"PASS q={quorum} same Sentinel ID restored, usable=2; promoted; revoked=401 other=200 "
          "retry=204,204 fresh=200")


if __name__ == "__main__":
    def interrupted(*_):
        raise SystemExit("verification interrupted; cleaning owned processes")

    for interrupt in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(interrupt, interrupted)
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-server", type=Path, required=True)
    binary = parser.parse_args().redis_server.resolve()
    for quorum in (2, 1):
        with tempfile.TemporaryDirectory(prefix="mcl-session-votes-") as tmp, ExitStack() as stack:
            exercise(binary, Path(tmp), stack, quorum)
