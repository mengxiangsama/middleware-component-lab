#!/usr/bin/env python3
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from bson import json_util
import pymongo
from pymongo import MongoClient
from pymongo.errors import PyMongoError


REPLICA_SET = "rs0"
DB = "change_stream_lab"
ORDER_ID = "order-101"
STATUS_UPDATES = [{
    "$match": {
        "operationType": "update",
        "updateDescription.updatedFields.status": {"$exists": True},
    },
}]
WATCH_OPTIONS = {"max_await_time_ms": 250}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def client_at(port, with_replica_set=True):
    parameters = f"&replicaSet={REPLICA_SET}" if with_replica_set else ""
    return MongoClient(
        f"mongodb://127.0.0.1:{port}/?directConnection=true{parameters}",
        serverSelectionTimeoutMS=1500,
        timeoutMS=5000,
        w="majority",
    )


def wait_for(description, ready):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.25)
    raise TimeoutError(f"Timed out waiting for {description}")


def temporary_listener_ready(process, log):
    if process.poll() is not None:
        raise RuntimeError(f"Temporary mongod exited with code {process.returncode}")
    return '"msg":"Waiting for connections"' in log.read_text(encoding="utf-8")


def initiate(port):
    with client_at(port, with_replica_set=False) as admin:
        admin.admin.command({
            "replSetInitiate": {
                "_id": REPLICA_SET,
                "members": [{"_id": 0, "host": f"localhost:{port}"}],
            },
        })


def writable_primary(client):
    try:
        hello = client.admin.command("hello")
    except PyMongoError:
        return False
    return hello.get("setName") == REPLICA_SET and hello.get("isWritablePrimary") is True


def update_order(orders, **fields):
    result = orders.update_one({"_id": ORDER_ID}, {"$set": fields})
    require(result.modified_count == 1, f"Source update did not modify {ORDER_ID}: {fields}")


def save_token(checkpoint, token):
    temporary = checkpoint.with_suffix(".tmp")
    text = json_util.dumps(token, json_options=json_util.CANONICAL_JSON_OPTIONS)
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(checkpoint)


def consume_status(stream, projection, checkpoint, expected):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        change = stream.try_next()
        if change is not None:
            break
    else:
        raise TimeoutError(f"No order status event for {expected}")

    order_id = change["documentKey"]["_id"]
    status = change["updateDescription"]["updatedFields"].get("status")
    require((order_id, status) == (ORDER_ID, expected), f"Unexpected change: {(order_id, status)}")
    projection.update_one({"_id": order_id}, {"$set": {"status": status}}, upsert=True)
    save_token(checkpoint, change["_id"])
    print(f"Consumer {os.getpid()} applied {order_id} -> {status} and saved its token", flush=True)
    return change["_id"]


def consume(port, checkpoint, phase):
    with client_at(port) as client:
        orders = client[DB].orders
        projection = client[DB].order_status_projection
        if phase == "first":
            with orders.watch(STATUS_UPDATES, **WATCH_OPTIONS) as stream:
                update_order(orders, status="PAID")
                consume_status(stream, projection, checkpoint, "PAID")
            return

        token = json_util.loads(checkpoint.read_text(encoding="utf-8"))
        with orders.watch(STATUS_UPDATES, resume_after=token, **WATCH_OPTIONS) as stream:
            consume_status(stream, projection, checkpoint, "PACKED")
            last_applied = consume_status(stream, projection, checkpoint, "SHIPPED")
            require(stream.try_next() is None, "Unexpected additional status event after resume")
        latest_token = json_util.loads(checkpoint.read_text(encoding="utf-8"))
        require(
            latest_token == last_applied and latest_token != token,
            "The saved checkpoint does not match the last applied status event",
        )


def start_consumer(port, checkpoint, phase):
    subprocess.run(
        [sys.executable, str(Path(__file__).resolve()),
         "--worker", phase, "--port", str(port), "--checkpoint", str(checkpoint)],
        timeout=35, check=True,
    )


def verify(mongod):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with TemporaryDirectory(prefix="mcl-mongo-resume-") as scratch:
        data = Path(scratch) / "data"
        data.mkdir()
        log = Path(scratch) / "mongod.log"
        with log.open("wb") as output:
            process = subprocess.Popen(
                [str(mongod), "--dbpath", str(data), "--port", str(port),
                 "--replSet", REPLICA_SET, "--bind_ip", "127.0.0.1",
                 "--oplogSize", "128", "--wiredTigerCacheSizeGB", "0.25"],
                stdout=output, stderr=subprocess.STDOUT,
            )
        try:
            wait_for("temporary mongod", lambda: temporary_listener_ready(process, log))
            initiate(port)
            with client_at(port) as writer:
                verify_flow(writer, port, Path(scratch) / "checkpoint.ejson")
        except Exception:
            print("\n".join(log.read_text(encoding="utf-8").splitlines()[-10:]), file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def verify_flow(writer, port, checkpoint):
    wait_for("the single-node replica set PRIMARY", lambda: writable_primary(writer))
    db = writer[DB]
    orders = db.orders
    projection = db.order_status_projection
    pending = {"_id": ORDER_ID, "status": "PENDING"}
    paid = {"_id": ORDER_ID, "status": "PAID"}
    shipped = {"_id": ORDER_ID, "status": "SHIPPED"}
    orders.insert_one(pending)
    print(f"MongoDB {writer.server_info()['version']} | PyMongo {pymongo.version}", flush=True)

    start_consumer(port, checkpoint, "first")
    require(projection.find_one({"_id": ORDER_ID}) == paid, "The first consumer did not persist PAID")
    update_order(orders, status="PACKED")
    update_order(orders, note="Thermal label printed")
    update_order(orders, status="SHIPPED")
    require(orders.find_one({"_id": ORDER_ID})["status"] == "SHIPPED", "The source did not reach SHIPPED")
    require(projection.find_one({"_id": ORDER_ID}) == paid, "The offline projection did not stay PAID")
    print("First process exited; writer updated PACKED, note and SHIPPED", flush=True)

    start_consumer(port, checkpoint, "resume")
    require(list(projection.find()) == [shipped], "The resumed projection did not converge to SHIPPED")
    print("Resume passed: PACKED then SHIPPED, one SHIPPED projection", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mongod", type=Path, help="path to the official MongoDB server binary")
    parser.add_argument("--worker", choices=("first", "resume"))
    parser.add_argument("--port", type=int)
    parser.add_argument("--checkpoint", type=Path)
    args = parser.parse_args()
    if args.worker:
        if args.port is None or args.checkpoint is None:
            parser.error("--worker requires --port and --checkpoint")
        consume(args.port, args.checkpoint, args.worker)
    else:
        if args.mongod is None or not os.access(args.mongod, os.X_OK):
            parser.error("--mongod must point to an executable MongoDB server binary")
        verify(args.mongod.resolve())


if __name__ == "__main__":
    main()
