"""Verify partial Bulk failure and selective replay on a temporary Elasticsearch node."""

import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4


HOST = "127.0.0.1"
INDEX = "products-bulk-retry"
GOOD_ID = "SKU-101"
BAD_ID = "SKU-102"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def request(port, method, path, body=None, *, ndjson=False, timeout=45):
    headers = {}
    if body is not None:
        headers["Content-Type"] = "application/x-ndjson" if ndjson else "application/json"
        body = body if ndjson else json.dumps(body).encode("utf-8")
    connection = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        payload = response.read()
        if response.status != 200:
            raise RuntimeError(f"{method} {path}: HTTP {response.status}: {payload.decode()}")
        return json.loads(payload)
    finally:
        connection.close()


def bulk(port, documents):
    lines = []
    for sku, document in documents.items():
        lines.extend(({"index": {"_id": sku}}, document))
    body = "".join(json.dumps(line) + "\n" for line in lines).encode("utf-8")
    return request(port, "POST", f"/{INDEX}/_bulk?refresh=wait_for", body, ndjson=True)


def search(port):
    result = request(port, "POST", f"/{INDEX}/_search", {
        "query": {"match": {"title": "coffee"}},
        "version": True,
        "seq_no_primary_term": True,
    })
    require(not result["timed_out"] and result["_shards"]["failed"] == 0, "Search was incomplete")
    return {hit["_id"]: hit for hit in result["hits"]["hits"]}


def verify(port):
    created = request(port, "PUT", f"/{INDEX}", {
        "settings": {"number_of_shards": 1, "number_of_replicas": 0, "refresh_interval": "1s"},
        "mappings": {"properties": {"title": {"type": "text"}, "stock": {"type": "integer", "coerce": False}}},
    })
    require(created["acknowledged"] and created["shards_acknowledged"],
            f"Index was not ready to accept writes: {created}")

    good_product = {"title": "Coffee filter", "stock": 12}
    wrong_product = {"title": "Coffee grinder", "stock": "out of stock"}
    first = bulk(port, {GOOD_ID: good_product, BAD_ID: wrong_product})
    require(first["errors"] is True, "The HTTP 200 bulk response should contain an item error")
    items = [entry["index"] for entry in first["items"]]
    require([(item["_id"], item["status"]) for item in items] == [(GOOD_ID, 201), (BAD_ID, 400)],
            f"Unexpected first batch results: {items}")
    error = items[1]["error"]
    require(error["type"] == "document_parsing_exception" and "[stock]" in error["reason"],
            f"The failed item must fail to parse the stock field: {error}")
    print(f"First bulk HTTP 200: {GOOD_ID}=201, {BAD_ID}=400 ({error['type']}, stock)")

    before = search(port)
    require(set(before) == {GOOD_ID} and before[GOOD_ID]["_source"] == good_product,
            f"Only the first product should be searchable: {before}")
    print(f"Search after partial failure: {sorted(before)}")

    corrected = {BAD_ID: {**wrong_product, "stock": 0}}
    replay = {item["_id"]: corrected[item["_id"]] for item in items if "error" in item}
    require(list(replay) == [BAD_ID], f"Only the failed product should be replayed: {replay}")
    second = bulk(port, replay)
    statuses = [(entry["index"]["_id"], entry["index"]["status"]) for entry in second["items"]]
    require(second["errors"] is False and statuses == [(BAD_ID, 201)], f"Unexpected replay: {second}")
    print(f"Replay bulk HTTP 200: only {BAD_ID}=201")

    after = search(port)
    require({sku: hit["_source"] for sku, hit in after.items()} == {GOOD_ID: good_product, **corrected},
            f"Both products should now be searchable with integer stock: {after}")
    write_metadata = ("_version", "_seq_no", "_primary_term")
    require(all(before[GOOD_ID][field] == after[GOOD_ID][field] for field in write_metadata),
            "The successful product was rewritten during replay")
    print(f"Search after replay: {sorted(after)}; {GOOD_ID} version and sequence unchanged")


def wait_for_ready(process, port, name):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Elasticsearch exited during startup with status {process.returncode}")
        try:
            node = request(port, "GET", "/", timeout=5)
        except (OSError, http.client.HTTPException, RuntimeError):
            time.sleep(0.5)
            continue
        require(node.get("cluster_name") == name and node.get("tagline") == "You Know, for Search",
                "The loopback listener is not the temporary Elasticsearch node")
        try:
            health = request(port, "GET", "/_cluster/health?wait_for_status=yellow&timeout=1s", timeout=5)
        except (OSError, http.client.HTTPException, RuntimeError):
            time.sleep(0.5)
            continue
        if not health["timed_out"]:
            print(f"Elasticsearch {node['version']['number']} on loopback port {port}")
            return
    raise RuntimeError("Elasticsearch did not become ready in 120 seconds")


def run(extracted):
    executable = extracted / "bin/elasticsearch"
    if not executable.is_file():
        raise SystemExit(f"Expected bin/elasticsearch under {extracted}")
    with TemporaryDirectory(prefix="elasticsearch-bulk-retry-") as work:
        root = Path(work)
        config = root / "config"
        shutil.copytree(extracted / "config", config)
        (root / "tmp").mkdir()
        env = os.environ.copy()
        env.pop("ES_JAVA_HOME", None)
        env.update(ES_PATH_CONF=str(config), ES_TMPDIR=str(root / "tmp"), ES_JAVA_OPTS="-Xms512m -Xmx512m")
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            port = listener.getsockname()[1]
        name = f"bulk-retry-{uuid4().hex}"
        command = [
            str(executable),
            f"-Ecluster.name={name}",
            f"-Epath.data={root / 'data'}",
            f"-Epath.logs={root / 'logs'}",
            f"-Enetwork.host={HOST}",
            f"-Ehttp.port={port}",
            "-Etransport.port=0",
            "-Ediscovery.type=single-node",
            # This throwaway node writes two tiny documents, even on a host above the disk watermark.
            "-Ecluster.routing.allocation.disk.threshold_enabled=false",
            "-Expack.security.enabled=false",
            "-Expack.ml.enabled=false",
            "-Eingest.geoip.downloader.enabled=false",
        ]
        log_path = root / "node.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                wait_for_ready(process, port, name)
                verify(port)
            except Exception:
                print("\n".join(log_path.read_text(errors="replace").splitlines()[-25:]), file=sys.stderr)
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=25)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elasticsearch_home", type=Path, help="path to the extracted Elasticsearch distribution")
    run(parser.parse_args().elasticsearch_home.resolve())
