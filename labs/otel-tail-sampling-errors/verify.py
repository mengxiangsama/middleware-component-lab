#!/usr/bin/env python3
import argparse
import json
import os
import re
import socket
import subprocess
import tempfile
import time
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path

CONFIG = Path(__file__).with_name("collector.yaml").resolve()
ERROR_TRACE = "a" * 32
HEALTHY_TRACE = "b" * 32
PARENT_ID = "1" * 16
CHILD_ID = "2" * 16
HEALTHY_ID = "3" * 16
DECISION_COUNTER = "otelcol_processor_tail_sampling_global_count_traces_sampled"
SENT_SPANS_COUNTER = "otelcol_exporter_sent_spans"


def local_ports():
    with closing(socket.socket()) as otlp, closing(socket.socket()) as metrics:
        otlp.bind(("127.0.0.1", 0))
        metrics.bind(("127.0.0.1", 0))
        return otlp.getsockname()[1], metrics.getsockname()[1]


def request(port, method, path, payload=None):
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as connection:
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        body = response.read().decode()
        if response.status != 200:
            raise RuntimeError(f"{method} {path} returned HTTP {response.status}: {body}")
        return body


def send_span(port, service, trace_id, span_id, name, status, start, end, parent_id=None):
    span = {
        "traceId": trace_id,
        "spanId": span_id,
        "name": name,
        "kind": 2,
        "startTimeUnixNano": str(start),
        "endTimeUnixNano": str(end),
        "status": {"code": status},
    }
    if parent_id is not None:
        span["parentSpanId"] = parent_id
    payload = {
        "resourceSpans": [{
            "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
            "scopeSpans": [{"scope": {"name": "tail-sampling-lab"}, "spans": [span]}],
        }],
    }
    response = json.loads(request(port, "POST", "/v1/traces", json.dumps(payload)))
    rejected = int(response.get("partialSuccess", {}).get("rejectedSpans", 0))
    require(rejected == 0, f"OTLP rejected span {name}: {response}")


def counter(metrics, name, labels=None):
    total = 0
    samples = re.findall(rf"^{re.escape(name)}(?:\{{([^\n]*)\}})? ([^\s]+)", metrics, re.MULTILINE)
    for attributes, value in samples:
        if labels is None or all(f'{key}="{expected}"' in attributes.split(",")
                                 for key, expected in labels.items()):
            total += int(float(value))
    return total


def wait_for(process, check, description):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Collector exited with status {process.returncode}")
        try:
            if check():
                return
        except (OSError, HTTPException):
            pass
        time.sleep(0.1)
    raise RuntimeError(f"Timed out waiting for {description}")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(collector):
    otlp_port, metrics_port = local_ports()
    env = dict(os.environ, LAB_OTLP_HTTP_ENDPOINT=f"127.0.0.1:{otlp_port}", LAB_METRICS_PORT=str(metrics_port))
    with tempfile.TemporaryDirectory(prefix="otel-tail-sampling-") as directory:
        log_path = Path(directory) / "collector.log"
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                [collector, "--config", str(CONFIG)], env=env, stdout=log, stderr=subprocess.STDOUT
            )
            try:
                verify(process, log_path, otlp_port, metrics_port)
            except Exception as error:
                raise RuntimeError(f"{error}\nCollector log:\n{log_path.read_text()}") from error
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


def verify(process, log_path, otlp_port, metrics_port):
    def read_metrics():
        return request(metrics_port, "GET", "/metrics")

    def ready():
        with socket.create_connection(("127.0.0.1", otlp_port), timeout=1):
            return bool(read_metrics())

    wait_for(process, ready, "the OTLP and metrics listeners")
    now = time.time_ns()
    started = time.monotonic()
    send_span(otlp_port, "shipment-api", ERROR_TRACE, PARENT_ID, "shipment-success-parent", 1,
              now - 5_000_000, now)
    send_span(otlp_port, "shipment-api", HEALTHY_TRACE, HEALTHY_ID, "healthy-shipment", 1,
              now - 2_000_000, now)
    send_span(otlp_port, "carrier-api", ERROR_TRACE, CHILD_ID, "carrier-error-child", 2,
              now - 4_000_000, now - 1_000_000, parent_id=PARENT_ID)
    require(time.monotonic() - started < 4, "Spans must arrive within the 4s decision window")

    wait_for(process, lambda: counter(read_metrics(), DECISION_COUNTER) >= 2, "both sampling decisions")
    metrics = read_metrics()
    accepted = counter(metrics, "otelcol_receiver_accepted_spans", {"receiver": "otlp"})
    sampled = counter(metrics, DECISION_COUNTER, {"decision": "sampled"})
    not_sampled = counter(metrics, DECISION_COUNTER, {"decision": "not_sampled"})
    require((accepted, sampled, not_sampled) == (3, 1, 1),
            f"Unexpected sampling counts: {accepted=}, {sampled=}, {not_sampled=}")

    def exported_spans():
        return counter(read_metrics(), SENT_SPANS_COUNTER, {"exporter": "debug"})

    wait_for(process, lambda: exported_spans() >= 2, "the debug exporter to emit both spans")
    exported = exported_spans()
    require(exported == 2, f"Expected two exported spans, got {exported}")

    log = log_path.read_text()
    blocks = re.split(r"Span #\d+", log)[1:]
    require(len(blocks) == 2, "Expected exactly two spans in the debug exporter")
    spans = {}
    for block in blocks:
        fields = dict(re.findall(r"^[ \t]*(Trace ID|Parent ID|ID|Name|Status code)[ \t]*:(.*)$",
                                 block, re.MULTILINE))
        spans[fields["Name"].strip()] = {key: value.strip() for key, value in fields.items()}
    require(spans.get("shipment-success-parent") == {
        "Name": "shipment-success-parent", "Trace ID": ERROR_TRACE, "ID": PARENT_ID, "Parent ID": "", "Status code": "Ok",
    }, "The retained trace must include the successful root span")
    require(spans.get("carrier-error-child") == {
        "Name": "carrier-error-child", "Trace ID": ERROR_TRACE, "ID": CHILD_ID, "Parent ID": PARENT_ID, "Status code": "Error",
    }, "The retained trace must include the errored child linked to the root span")
    require(HEALTHY_TRACE not in log and "healthy-shipment" not in log, "The healthy trace must not be exported")
    print(f"OTLP requests=3, accepted spans={accepted}")
    print(f"Tail sampling decisions: sampled={sampled}, not_sampled={not_sampled}")
    print(f"Debug exporter: {exported} spans, OK root + ERROR child on trace {ERROR_TRACE}")
    print("Healthy trace absent after the sampling decision")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify error-only tail sampling via OTLP/HTTP")
    parser.add_argument("--collector", default="otelcol-contrib", help="Path to the Collector contrib executable")
    run(parser.parse_args().collector)
