#!/usr/bin/env python3
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

# Load the exact Python driver bundled with cqlsh in the isolated Cassandra image.
runpy.run_path(str(Path(os.environ["CASSANDRA_HOME"]) / "bin" / "cqlsh.py"))
from cassandra import ConsistencyLevel, __version__ as driver_version
from cassandra.cluster import Cluster
from cassandra.query import SimpleStatement, dict_factory

WAREHOUSE = "east"
SKU = "sku-tripod"
KEY = (WAREHOUSE, SKU)
SELECT = SimpleStatement(
    "SELECT available, stock_version, reserved_order FROM lwt_lab.stock WHERE warehouse = %s AND sku = %s",
    consistency_level=ConsistencyLevel.QUORUM,
)
UPDATE = SimpleStatement(
    "UPDATE lwt_lab.stock SET available = %s, stock_version = %s, reserved_order = %s "
    "WHERE warehouse = %s AND sku = %s IF available = %s AND stock_version = %s",
    consistency_level=ConsistencyLevel.QUORUM,
    serial_consistency_level=ConsistencyLevel.SERIAL,
)


def expect(condition, message):
    if not condition:
        raise RuntimeError(message)


def new_cluster():
    return Cluster(["127.0.0.1"], port=9042, connect_timeout=5, control_connection_timeout=5)


def read_stock(session):
    return session.execute(SELECT, KEY, timeout=8).one()


def compare_and_update(session, available, version, order, expected_qty, expected_version):
    values = (available, version, order, *KEY, expected_qty, expected_version)
    return session.execute(UPDATE, values, timeout=8).one()


def initialize(session):
    session.execute("""
        CREATE KEYSPACE lwt_lab WITH replication = {'class': 'NetworkTopologyStrategy', 'datacenter1': 1}
    """, timeout=8)
    session.execute("""
        CREATE TABLE lwt_lab.stock (
            warehouse text,
            sku text,
            available int,
            stock_version int,
            reserved_order text,
            PRIMARY KEY ((warehouse, sku))
        )
    """, timeout=8)
    insert = SimpleStatement(
        "INSERT INTO lwt_lab.stock (warehouse, sku, available, stock_version, reserved_order) "
        "VALUES (%s, %s, 1, 1, '')",
        consistency_level=ConsistencyLevel.QUORUM,
    )
    session.execute(insert, KEY, timeout=8)


def buyer(order, both_read):
    with new_cluster() as client:
        session = client.connect()
        session.row_factory = dict_factory
        snapshot = read_stock(session)
        expect(snapshot == {"available": 1, "stock_version": 1, "reserved_order": ""},
               f"{order} did not read the initial stock: {snapshot}")
        both_read.wait(timeout=12)
        return compare_and_update(session, 0, 2, order, snapshot["available"], snapshot["stock_version"])


def verify():
    with new_cluster() as admin:
        session = admin.connect()
        session.row_factory = dict_factory
        server = session.execute("SELECT release_version, data_center FROM system.local", timeout=8).one()
        expect(server["data_center"] == "datacenter1", f"unexpected node configuration: {server}")
        print(f"Cassandra {server['release_version']}, bundled Python driver {driver_version}")
        initialize(session)

        both_read = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as workers:
            orders = ("order-a", "order-b")
            futures = [workers.submit(buyer, order, both_read) for order in orders]
            results = {order: future.result(timeout=25) for order, future in zip(orders, futures)}
        winners = [order for order, row in results.items() if row["[applied]"] is True]
        expect(len(winners) == 1, f"expected exactly one applied reservation: {results}")
        winner = winners[0]
        loser = next(order for order in orders if order != winner)
        lose_result = results[loser]
        expect(lose_result == {"[applied]": False, "available": 0, "stock_version": 2},
               f"unexpected rejection for {loser}: {lose_result}")
        print(f"Both buyers read available=1, version=1. {winner} [applied]=true; "
              f"{loser} [applied]=false, current available=0, version=2.")

        reserved = read_stock(session)
        expect(reserved == {"available": 0, "stock_version": 2, "reserved_order": winner},
               f"unexpected committed reservation: {reserved}")
        print(f"Ordinary QUORUM read: available=0, version=2, reserved_order={winner}.")

        restock = compare_and_update(session, 1, 3, "", 0, 2)
        expect(restock["[applied]"] is True, f"restock did not apply: {restock}")
        stale = compare_and_update(session, 0, 2, loser, 1, 1)
        expect(stale == {"[applied]": False, "available": 1, "stock_version": 3},
               f"stale reservation was not rejected after restock: {stale}")
        restocked = read_stock(session)
        expect(restocked == {"available": 1, "stock_version": 3, "reserved_order": ""},
               f"stale attempt changed restocked inventory: {restocked}")
        print("Restock applied, version=3. An old version-1 reservation remained rejected despite available=1.")


if __name__ == "__main__":
    verify()
