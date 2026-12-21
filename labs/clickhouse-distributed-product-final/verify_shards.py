"""Two ClickHouse processes and native Distributed SQL, entirely synthetic."""
from contextlib import ExitStack, contextmanager, closing
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from xml.sax.saxutils import escape

LAB = Path(__file__).resolve().parent
DDL = (LAB / "local.sql").read_text()
REC = (LAB / "reconcile.sql").read_text()


def reserve_ports(count):
    with ExitStack() as stack:
        peers = [stack.enter_context(closing(socket.socket())) for _ in range(count)]
        for peer in peers:
            peer.bind(("127.0.0.1", 0))
        return [p.getsockname()[1] for p in peers]


def server_config(work, http, native, cluster_ports):
    hosts = "".join(f"<shard><replica><host>127.0.0.1</host><port>{port}</port>"
                    "</replica></shard>" for port in cluster_ports)
    users = """<clickhouse>
      <profiles><default><max_threads>2</max_threads></default></profiles>
      <users><default><password></password><networks><ip>127.0.0.1</ip></networks>
         <profile>default</profile><quota>default</quota></default></users>
      <quotas><default/></quotas>
    </clickhouse>"""
    config = f"""<clickhouse>
      <listen_host>127.0.0.1</listen_host><http_port>{http}</http_port><tcp_port>{native}</tcp_port>
      <timezone>UTC</timezone><path>{escape(str(work))}/data/</path>
      <tmp_path>{escape(str(work))}/tmp/</tmp_path><users_config>users.xml</users_config>
      <background_pool_size>4</background_pool_size>
      <background_schedule_pool_size>4</background_schedule_pool_size>
      <merge_tree><number_of_free_entries_in_pool_to_execute_mutation>2</number_of_free_entries_in_pool_to_execute_mutation></merge_tree>
      <remote_servers><fixture>{hosts}</fixture></remote_servers>
      <logger><level>warning</level><console>true</console></logger>
    </clickhouse>"""
    return users, config


@contextmanager
def shard(binary, work, http, native, cluster_ports):
    from verify_server import Http

    work.mkdir(parents=True)
    users, config = server_config(work, http, native, cluster_ports)
    (work / "users.xml").write_text(users)
    (work / "config.xml").write_text(config)
    log_path = work / "server.log"
    db = Http(http)
    with log_path.open("wb") as log:
        proc = subprocess.Popen([str(binary), "server", "--config-file", "config.xml"],
                                cwd=work, stdout=log, stderr=subprocess.STDOUT,
                                env=os.environ | {"CLICKHOUSE_WATCHDOG_ENABLE": "0"})
        try:
            deadline = time.monotonic() + 18
            while True:
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"shard did not start: port={http}")
                try:
                    assert db.query("SELECT version()", "TSVRaw").strip() == "22.8.5.29"
                    break
                except URLError:
                    time.sleep(.15)
            yield db
        except Exception:
            print(log_path.read_text(errors="replace")[-6000:], file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def rows(db, sql, **params):
    try:
        return [json.loads(x) for x in db.query(sql, "JSONEachRow", params).splitlines()]
    except HTTPError as exc:
        raise RuntimeError(exc.read().decode(errors="replace")) from exc


def reconcile(db, *, shop_id=1, history=False):
    # Select between two fixed inputs. No table name comes from a user request.
    sql = REC
    if history:
        if sql.count("FROM products_stable") != 1:
            raise RuntimeError("cannot switch reconciliation to retained events")
        sql = sql.replace("FROM products_stable", "FROM products_history")
    records = rows(db, sql, shop_id=shop_id)
    result = {r["sku_id"]: (r["chosen_version"], r["live_stock"], r["state"]) for r in records}
    if len(result) != len(records) or any(r["shop_id"] != shop_id for r in records):
        raise ValueError("duplicate SKU or unexpected shop in reconciliation")
    return result


def run(left, right):
    for db in (left, right):
        for sql in filter(str.strip, DDL.split(";")):
            db.query(sql)
    assert rows(left, "SELECT uniqExact(shard_num) AS shards, uniqExact(port) AS ports "
                      "FROM system.clusters WHERE cluster='fixture'") == [{"shards": 2, "ports": 2}]

    try:
        left.query("SELECT * FROM plain_local FINAL")
    except (HTTPError, subprocess.CalledProcessError) as exc:
        text = exc.read().decode(errors="replace") if isinstance(exc, HTTPError) else exc.stderr
        assert "FINAL" in text and ("ILLEGAL_FINAL" in text or "not support" in text), text
    else:
        raise AssertionError("the plain local MergeTree unexpectedly accepted FINAL")

    left.query("INSERT INTO mutable_key VALUES (1,100,1,7,0),(1,100,2,2,0)")
    left.query("INSERT INTO product_local VALUES (3,100,1,7,0),(3,100,2,2,0)")
    assert rows(left, "SELECT count() AS n,sum(stock) AS stock_sum FROM mutable_key FINAL") == [
        {"n": 2, "stock_sum": 9}]
    assert rows(left, "SELECT count() AS n,sum(stock) AS stock_sum FROM product_local FINAL WHERE shop_id=3") == [
        {"n": 1, "stock_sum": 2}]
    print("plain MergeTree rejects FINAL; same shard stock in ORDER BY=9, stable key=2")

    left.query("INSERT INTO product_local VALUES (1,100,1,7,0),(1,101,1,5,0),(1,102,1,3,0),(2,100,1,99,0)")
    right.query("INSERT INTO product_local VALUES (1,100,2,2,0),(1,101,2,0,1)")
    for name, target, key in (("products_random", "product_local", "rand()"),
                              ("products_stable", "product_local", "sku_id"),
                              ("products_shard_latest", "product_local_latest", "sku_id")):
        left.query(f"CREATE TABLE {name} AS product_local "
                   f"ENGINE=Distributed('fixture','default','{target}',{key})")
    for source in ("products_random", "products_stable"):
        assert rows(left, f"SELECT count() AS n FROM {source} WHERE shop_id=1") == [{"n": 5}]
    assert rows(left, """SELECT sum(stock) AS stock FROM products_shard_latest WHERE shop_id=1 AND deleted=0""") == [
        {"stock": 17}]
    assert rows(left, """SELECT sum(selected) AS stock FROM (
        SELECT sku_id, argMax(stock,event_version) AS selected FROM products_stable
        WHERE shop_id=1 AND deleted=0 GROUP BY sku_id)""") == [{"stock": 10}]

    expected = {100: (2, 2, "LIVE"), 101: (2, None, "DELETED"), 102: (1, 3, "LIVE")}
    assert reconcile(left) == expected
    assert sum(v[1] for v in expected.values() if v[2] == "LIVE") == 5
    print("two shards with split versions: shard-local FINAL=17, premature delete filter=10, global latest=5")

    # New writes through the stable front door are colocated by SKU. This does
    # not move (or hide) the already split rows for shop 1.
    for version, amount in ((1, 8), (2, 4)):
        left.query(f"INSERT INTO products_stable SETTINGS insert_distributed_sync=1 "
                   f"VALUES (4,201,{version},{amount},0)")
    counts = [rows(db, "SELECT count() AS n FROM product_local WHERE shop_id=4")[0]["n"]
              for db in (left, right)]
    assert sorted(counts) == [0, 2], counts
    assert rows(left, "SELECT sum(stock) AS stock FROM products_shard_latest WHERE shop_id=4") == [{"stock": 4}]
    assert reconcile(left) == expected
    print("same-SKU future inserts colocalized; old split versions still need reconciliation")

    # An exact copy of C and two different highest-version payloads for D.
    right.query("INSERT INTO product_local VALUES (1,102,1,3,0),(1,103,9,5,0)")
    left.query("INSERT INTO product_local VALUES (1,103,9,6,0)")
    assert reconcile(left) == expected | {103: (9, None, "CONFLICT")}
    print("exact top-version replay counted once; conflicting top-version payloads quarantined")


if __name__ == "__main__":
    from verify_server import terminate

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, terminate)
    binary, root = (Path(p).resolve() for p in sys.argv[1:])
    h1, h2, t1, t2 = reserve_ports(4)
    with shard(binary, root / "s1", h1, t1, (t1,t2)) as left:
        with shard(binary, root / "s2", h2, t2, (t1,t2)) as right:
            run(left, right)
        # The second process is now stopped: don't turn a partial read into a total.
        query = REC.rstrip() + ", connections_with_failover_max_tries = 1"
        try:
            rows(left, query, shop_id=1)
        except RuntimeError as exc:
            assert ("Connection refused" in str(exc) or "ALL_CONNECTION_TRIES_FAILED" in str(exc)), exc
        else:
            raise AssertionError("a missing shard was silently accepted")
        partial = rows(left, query.replace("skip_unavailable_shards = 0", "skip_unavailable_shards = 1"), shop_id=1)
        assert sum(r["live_stock"] or 0 for r in partial if r["state"] == "LIVE") == 21, partial
        assert not any(r["state"] == "CONFLICT" for r in partial), partial
        print("stopped shard: full reconciliation rejected; opt-in partial read falsely shows 21 and no conflict")
