"""Exercise stale Memcached page writes against one authoritative MySQL quota."""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import pymysql

from check import HERE, balances, race
from verify import interrupt, main
from verify_lifecycle import SCOPE, call, change_campaign, request_coupon


class TermsCache:
    def __init__(self, wire):
        self.wire = wire

    def line(self):
        data = self.wire.readline()
        if not data.endswith(b"\r\n"):
            raise ConnectionError("incomplete Memcached reply")
        return data[:-2]

    def command(self, data):
        self.wire.write(data + b"\r\n")
        return self.line()

    def get(self, key):
        header = self.command(b"get " + key)
        if header == b"END":
            return None
        value = self.line()
        assert header == b"VALUE %s 0 %d" % (key, len(value))
        assert self.line() == b"END"
        return value

    def set(self, key, value):
        # Fixed ASCII fixture text, relative TTL 60 seconds.
        assert b"\r" not in value and b"\n" not in value
        assert self.command(b"set %s 0 60 %d\r\n%s" % (key, len(value), value)) == b"STORED"


@contextmanager
def memcached(binary):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with TemporaryDirectory(prefix="memcached-mysql-") as temp:
        with (Path(temp) / "memcached.log").open("w+") as log:
            proc = subprocess.Popen([binary, "-l", "127.0.0.1", "-p", str(port),
                                     "-U", "0", "-m", "16", "-t", "1"], stdout=log, stderr=log)
            try:
                limit = time.monotonic() + 5
                while proc.poll() is None and time.monotonic() < limit:
                    try:
                        conn = socket.create_connection(("127.0.0.1", port), timeout=2)
                        break
                    except OSError:
                        time.sleep(.05)
                else:
                    log.seek(0)
                    raise RuntimeError(log.read())
                with closing(conn), conn.makefile("rwb", buffering=0) as wire:
                    cache = TermsCache(wire)
                    assert cache.command(b"version") == b"VERSION 1.6.46"
                    info, fields = cache.command(b"stats"), {}
                    while info != b"END":
                        label, key, value = info.split(b" ", 2)
                        assert label == b"STAT"
                        fields[key] = value
                        info = cache.line()
                    assert int(fields[b"pid"]) == proc.pid
                    yield cache
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)


def gate(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT revision,accepting FROM campaign WHERE tenant=%s AND campaign_id=%s", SCOPE)
        return cur.fetchone()


def terms_key(rev):
    return b"campaign:%d:%d:v%d" % (*SCOPE, rev)


def page(conn, cache, *, before_fill=lambda: None):
    assert conn.get_autocommit()
    rev, opened = gate(conn)
    if not opened:
        return "CLOSED", None
    key = terms_key(rev)
    terms = cache.get(key)
    if terms is None:
        with conn.cursor() as cur:
            cur.execute("SELECT terms FROM campaign WHERE tenant=%s AND campaign_id=%s AND revision=%s",
                        (*SCOPE, rev))
            row = cur.fetchone()
        if row is None:
            return "REFRESH", None
        terms = row[0]
        before_fill()
        cache.set(key, terms)
    if gate(conn) != (rev, 1):
        return "REFRESH", None
    return rev, terms


def exercise(cfg, _):
    with closing(pymysql.connect(**cfg)) as owner, owner.cursor() as obs, memcached(
            os.environ["MEMCACHED_LAB_BIN"]) as cache:
        obs.execute("SELECT VERSION()")
        assert obs.fetchone() == ("8.0.46",)
        obs.execute("CREATE DATABASE campaign_cached")
        owner.select_db("campaign_cached")
        for sql in (HERE / "schema.sql").read_text().split(";"):
            if sql.strip():
                obs.execute(sql)
        obs.execute("""ALTER TABLE campaign ADD COLUMN revision BIGINT UNSIGNED NOT NULL DEFAULT 1,
                       ADD COLUMN accepting TINYINT NOT NULL DEFAULT 1,
                       ADD COLUMN terms VARBINARY(64) NOT NULL DEFAULT 'early'""")
        obs.execute("""INSERT INTO campaign (tenant,campaign_id,issue_limit,member_limit,targeted)
                       VALUES (7,1,3,1,0)""")
        scoped = dict(cfg, database="campaign_cached")
        with closing(pymysql.connect(**scoped)) as api, closing(pymysql.connect(**scoped)) as ops:
            first = call(api, lambda c: request_coupon(c, 101, b"first", 1))
            assert first[0] == "issued"
            assert call(api, lambda c: request_coupon(c, 102, b"second", 1))[0] == "issued"

            def close_before_fill():
                assert call(ops, lambda c: change_campaign(c, 1, 0)) == "changed"

            assert page(api, cache, before_fill=close_before_fill) == ("REFRESH", None)
            assert cache.get(terms_key(1)) == b"early"  # stale write really reached Memcached
            assert page(api, cache) == ("CLOSED", None)
            assert call(api, lambda c: request_coupon(c, 103, b"third", 1)) == ("closed", None)
            assert call(api, lambda c: request_coupon(c, 101, b"first", 1)) == ("replay", first[1])

            def reopen(c):
                assert change_campaign(c, 2, 1) == "changed"
                c.execute("UPDATE campaign SET terms='reopened' WHERE tenant=%s AND campaign_id=%s", SCOPE)

            call(ops, reopen)
            assert cache.get(terms_key(1)) == b"early"
            assert call(api, lambda c: request_coupon(c, 103, b"third", 1)) == ("stale_page", None)
            assert page(api, cache) == (3, b"reopened")
            assert cache.get(terms_key(3)) == b"reopened" and page(api, cache) == (3, b"reopened")
            first_new, last = race(scoped, obs, lambda c: request_coupon(c, 103, b"third", 3),
                                   lambda c: request_coupon(c, 104, b"fourth", 3))
            assert first_new[0] == "issued" and last == ("sold_out", None)
            assert balances(obs, 1) == (3, ((101,1),(102,1),(103,1)), 3)
            assert call(api, lambda c: request_coupon(c, 101, b"first", 1)) == ("replay", first[1])
            print("Memcached 1.6.46/MySQL 8.0.46: late v1 fill remains but cannot reopen or issue")
            print("v3 loaded with changed terms; two members wait on last coupon; 3 issued, original replay retained")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main(*(Path(x).resolve() for x in sys.argv[1:]), exercise=exercise)
