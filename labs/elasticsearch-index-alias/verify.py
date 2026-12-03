"""Verify an Elasticsearch read/write alias swap on a temporary single-node cluster."""

import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4


HOST = "127.0.0.1"
ALIAS = "products-live"
OLD_INDEX = "products-v1"
NEW_INDEX = "products-v2"
SKU = "SKU-101"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def request(port, method, path, body=None, *, status=200, timeout=30):
    headers = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    connection = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        payload = response.read()
        if response.status != status:
            raise RuntimeError(f"{method} {path}: HTTP {response.status}: {payload.decode()}")
        return json.loads(payload)
    finally:
        connection.close()


def create_index(port, index, title_mapping):
    result = request(port, "PUT", f"/{index}", {
        "settings": {"number_of_shards": 1, "number_of_replicas": 0, "refresh_interval": "1s"},
        "mappings": {"properties": {"title": title_mapping, "stock": {"type": "integer"}}},
    })
    require(result["acknowledged"] and result["shards_acknowledged"], f"Index not ready: {result}")


def set_alias(port, actions, target):
    result = request(port, "POST", "/_aliases", {"actions": actions})
    require(result["acknowledged"] and not result.get("errors", False), f"Alias update failed: {result}")
    aliases = request(port, "GET", f"/_alias/{ALIAS}")
    require(aliases == {target: {"aliases": {ALIAS: {"is_write_index": True}}}},
            f"Unexpected read/write alias targets: {aliases}")


def assert_document(result, index, expected):
    require((result["_index"], result["_id"], result["_source"]) == (index, SKU, expected),
            f"Unexpected document: {result}")


def assert_search(port, index, expected, query):
    result = request(port, "POST", f"/{ALIAS}/_search", {"query": query})
    hits = result["hits"]["hits"]
    require(not result["timed_out"] and result["_shards"]["failed"] == 0 and len(hits) == 1,
            f"Expected exactly one complete search hit: {result}")
    assert_document(hits[0], index, expected)


def verify(port):
    create_index(port, OLD_INDEX, {"type": "text"})
    create_index(port, NEW_INDEX, {"type": "text", "fields": {"raw": {"type": "keyword"}}})
    set_alias(port, [{"add": {"index": OLD_INDEX, "alias": ALIAS, "is_write_index": True}}], OLD_INDEX)

    initial = {"title": "Coffee grinder", "stock": 5}
    title_match = {"match": {"title": "coffee"}}
    write_path = f"/{ALIAS}/_doc/{SKU}?require_alias=true&refresh=wait_for"
    initial_write = request(port, "PUT", write_path, initial, status=201)
    require(initial_write["_index"] == OLD_INDEX, f"Initial write missed {OLD_INDEX}: {initial_write}")
    assert_search(port, OLD_INDEX, initial, title_match)

    copied = request(port, "POST", "/_reindex?refresh=true", {
        "source": {"index": OLD_INDEX},
        "dest": {"index": NEW_INDEX, "op_type": "create"},
    })
    require(copied["total"] == copied["created"] == 1 and not copied["failures"],
            f"Reindex failed: {copied}")
    assert_document(request(port, "GET", f"/{NEW_INDEX}/_doc/{SKU}"), NEW_INDEX, initial)
    assert_search(port, OLD_INDEX, initial, title_match)
    print(f"Before swap: alias reads and writes {OLD_INDEX}; reindexed {SKU}, stock=5")

    set_alias(port, [
        {"remove": {"index": OLD_INDEX, "alias": ALIAS, "must_exist": True}},
        {"add": {"index": NEW_INDEX, "alias": ALIAS, "is_write_index": True}},
    ], NEW_INDEX)
    assert_search(port, NEW_INDEX, initial, title_match)
    assert_search(port, NEW_INDEX, initial, {"term": {"title.raw": initial["title"]}})
    print(f"One _aliases request: {ALIAS} now reads {NEW_INDEX}; exact title query matched")

    updated = {**initial, "stock": 9}
    later_write = request(port, "PUT", write_path, updated)
    require(later_write["_index"] == NEW_INDEX, f"Alias write missed {NEW_INDEX}: {later_write}")
    assert_search(port, NEW_INDEX, updated, title_match)
    assert_document(request(port, "GET", f"/{OLD_INDEX}/_doc/{SKU}"), OLD_INDEX, initial)
    print(f"After swap: {SKU} stock=9 in {NEW_INDEX}, historical stock=5 in {OLD_INDEX}")


def wait_for_ready(process, port, name):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Elasticsearch exited during startup with status {process.returncode}")
        try:
            node = request(port, "GET", "/", timeout=3)
            require(node.get("cluster_name") == name and node.get("tagline") == "You Know, for Search",
                    "The loopback listener is not the experiment node")
            health = request(port, "GET", "/_cluster/health?wait_for_status=yellow&timeout=2s", timeout=5)
            if not health["timed_out"]:
                print(f"Elasticsearch {node['version']['number']} on loopback port {port}")
                return
        except (OSError, http.client.HTTPException, RuntimeError):
            pass
        time.sleep(0.5)
    raise RuntimeError("Elasticsearch did not become ready within 120 seconds")


def signal_group(process, signum):
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        return False
    return True


def wait_for_shutdown(process, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        process.poll()
        if not signal_group(process, 0):
            return True
        time.sleep(0.2)
    return False


def stop_node(process):
    signal_group(process, signal.SIGTERM)
    if not wait_for_shutdown(process, timeout=40):
        signal_group(process, signal.SIGKILL)
        require(wait_for_shutdown(process, timeout=10), "The temporary Elasticsearch process group did not exit")


def run(extracted):
    executable = extracted / "bin/elasticsearch"
    if not executable.is_file():
        raise SystemExit(f"Expected bin/elasticsearch under {extracted}")
    with TemporaryDirectory(prefix="elasticsearch-index-alias-") as work:
        root = Path(work).resolve()
        config = root / "config"
        shutil.copytree(extracted / "config", config)
        (root / "tmp").mkdir()
        env = os.environ.copy()
        env.pop("ES_JAVA_HOME", None)
        env.update(ES_PATH_CONF=str(config), ES_TMPDIR=str(root / "tmp"), ES_JAVA_OPTS="-Xms512m -Xmx512m")
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            port = listener.getsockname()[1]
        name = f"index-alias-{uuid4().hex}"
        command = [
            str(executable),
            f"-Ecluster.name={name}",
            f"-Epath.data={root / 'data'}",
            f"-Epath.logs={root / 'logs'}",
            f"-Enetwork.host={HOST}",
            f"-Ehttp.port={port}",
            "-Etransport.port=0",
            "-Ediscovery.type=single-node",
            "-Ecluster.routing.allocation.disk.threshold_enabled=false",
            "-Expack.security.enabled=false",
            "-Expack.ml.enabled=false",
            "-Eingest.geoip.downloader.enabled=false",
        ]
        log_path = root / "node.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            try:
                wait_for_ready(process, port, name)
                verify(port)
            except Exception:
                print("\n".join(log_path.read_text(errors="replace").splitlines()[-25:]), file=sys.stderr)
                raise
            finally:
                stop_node(process)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elasticsearch_home", type=Path, help="path to the extracted Elasticsearch distribution")
    run(parser.parse_args().elasticsearch_home.resolve())
