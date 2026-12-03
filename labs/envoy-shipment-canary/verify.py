"""Run the Envoy shipment routes against two isolated HTTP upstreams."""

from collections import Counter
from contextlib import ExitStack, closing
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import subprocess
from time import monotonic, sleep
from uuid import uuid4


LAB = Path(__file__).resolve().parent
ENVOY = "envoyproxy/envoy:distroless-v1.40.2@sha256:09ca6f2140a61ad8df11779a4a30d52b48433d444466328494f9188c9c35eded"
PYTHON = "python:3.15.2-alpine3.24@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd"
PATH = "/shipments/101"
COHORT = "X-Release-Cohort"


def docker(*args, timeout=20):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def run_docker(*args, timeout=20):
    result = docker(*args, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"docker {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def bind_mount(source, destination):
    return f"type=bind,source={LAB / source},target={destination},readonly"


def request(connection, request_id, cohort=None, path=PATH):
    headers = {"X-Lab-Request-Id": request_id}
    if cohort is not None:
        headers[COHORT] = cohort
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    return response.status, response.read()


def probe(connection, request_id, cohort=None):
    status, body = request(connection, request_id, cohort)
    require(status == 200, f"Expected HTTP 200 for {request_id}, got {status}")
    data = json.loads(body)
    require(data["shipment"] == 101 and data["status"] == "READY", "Shipment response changed")
    require(data["request_id"] == request_id, "Upstream did not receive this request ID")
    require(data["cohort_header_present"] is False, "Upstream received the private routing header")
    require(data["version"] in {"stable", "canary"}, "Unknown upstream version")
    return data["version"]


def wait_for_upstreams(port, envoy):
    deadline = monotonic() + 40
    ready = set()
    while monotonic() < deadline:
        try:
            with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as connection:
                status, body = request(connection, "readiness")
                if status == 200:
                    ready.add(json.loads(body)["version"])
                    if ready == {"stable", "canary"}:
                        return
        except (OSError, HTTPException):
            pass
        sleep(0.1)
    logs = docker("logs", "--tail", "20", envoy).stderr.strip()
    raise RuntimeError(f"Envoy could not reach both upstreams. {logs}")


def verify(port):
    with closing(HTTPConnection("127.0.0.1", port, timeout=4)) as connection:
        qa_counts = Counter(probe(connection, f"qa-{i}", "qa") for i in range(16))
        require(qa_counts == {"canary": 16}, f"QA override misrouted a request: {qa_counts}")
        print("Exact QA override: stable=0 canary=16, upstream routing header absent")

        preview = Counter(probe(connection, f"preview-{i}", "qa-preview") for i in range(16))
        require(preview["stable"] > 0, f"Prefix-like header did not fall through: {preview}")
        print(f"Nonmatching header: stable={preview['stable']} canary={preview['canary']}, header absent")

        weighted = Counter(probe(connection, f"weighted-{i}") for i in range(800))
        require(100 <= weighted["canary"] <= 220, f"800-request sample outside tolerance: {weighted}")
        print(f"80/20 route, 800 requests: stable={weighted['stable']} canary={weighted['canary']}")

        status, _ = request(connection, "unrelated-path", "qa", "/different/101")
        require(status == 404, f"A different URL received HTTP {status} instead of 404")
        print("Different path with QA header: HTTP 404")


def main():
    network = "mcl-envoy-shipment-" + uuid4().hex[:8]
    envoy = f"{network}-envoy"
    with ExitStack() as cleanup:
        run_docker("network", "create", network)
        cleanup.callback(run_docker, "network", "rm", network)
        for version in ("stable", "canary"):
            name = f"{network}-{version}"
            cleanup.callback(docker, "rm", "-fv", name)
            run_docker("run", "-d", "--name", name, "--network", network, "--network-alias", version,
                       "--user", "65534:65534", "--mount", bind_mount("upstream.py", "/upstream.py"),
                       PYTHON, "python", "-B", "/upstream.py", version, timeout=240)

        cleanup.callback(docker, "rm", "-fv", envoy)
        run_docker("run", "-d", "--name", envoy, "--network", network,
                   "-p", "127.0.0.1::8080", "--mount", bind_mount("envoy.yaml", "/envoy.yaml"),
                   "--entrypoint", "/usr/local/bin/envoy", ENVOY,
                   "-c", "/envoy.yaml", "--log-level", "warning", "--concurrency", "1", timeout=240)
        binding = run_docker("port", envoy, "8080/tcp")
        require(binding.startswith("127.0.0.1:"), "Envoy is not published on loopback")
        port = int(binding.rsplit(":", 1)[1])
        wait_for_upstreams(port, envoy)
        print(run_docker("exec", envoy, "/usr/local/bin/envoy", "--version"))
        print(run_docker("exec", f"{network}-stable", "python", "--version"))
        verify(port)


if __name__ == "__main__":
    main()
