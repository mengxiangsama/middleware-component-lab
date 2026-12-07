from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode

TEMPLATE = Path(__file__).with_name("loki.yaml").read_text()
STREAM = '{app="shipment-lab"}'
PIECES = ['{"warehouse":"east","outcome":"dispatched"}',
          "plain legacy shipment line",
          '{"warehouse":"west","outcome":"dispatched"}']


def req(port, path, *, params=None, data=None):
    if params:
        path += "?" + urlencode(params)
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        if data is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(data), {"Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, response.read().decode()
    finally:
        conn.close()


def wait_for_ready(port, proc):
    limit = time.monotonic() + 20
    while time.monotonic() < limit and proc.poll() is None:
        try:
            if req(port, "/ready")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(0.1)
    raise AssertionError("Loki not ready")


def verify(port):
    now = time.time_ns()
    first = now - 1_000_000_000
    values = [[str(first + i * 1000), content] for i, content in enumerate(PIECES)]
    push = {"streams": [{"stream": {"app": "shipment-lab"}, "values": values}]}
    assert req(port, "/loki/api/v1/push", data=push)[0] == 204
    bounds = {"start": str(first - 1000), "end": str(now), "limit": 20}
    status, body = req(port, "/loki/api/v1/query_range",
                       params={**bounds, "query": STREAM + ' | json | __error__!=""'})
    assert status == 200, body
    bad = json.loads(body)["data"]["result"]
    assert len(bad) == 1 and bad[0]["stream"]["__error__"] == "JSONParserErr"
    assert [item[1] for item in bad[0]["values"]] == [PIECES[1]]
    for where, expected in (("", None), (' | __error__=""', {"east": 1, "west": 1})):
        metric = f"sum by (warehouse) (count_over_time({STREAM} | json{where} [5m]))"
        code, data = req(port, "/loki/api/v1/query", params={"query": metric, "time": str(now)})
        if expected is None:
            assert code != 200 and "JSONParserErr" in data, (code, data)
            print(f"unfiltered metric rejected (HTTP {code}, JSONParserErr)")
        else:
            assert code == 200, data
            series = json.loads(data)["data"]["result"]
            actual = {x["metric"]["warehouse"]: int(x["value"][1]) for x in series}
            assert actual == expected, actual
            print(f"filtered totals {actual}; diagnostic log query retained exactly 1 malformed entry")


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    print(subprocess.check_output([binary, "-version"], text=True, timeout=5).splitlines()[0])
    with TemporaryDirectory(prefix="loki-shipment-json-") as path:
        root = Path(path)
        with socket.socket() as http, socket.socket() as grpc:
            http.bind(("127.0.0.1", 0))
            grpc.bind(("127.0.0.1", 0))
            port, grpc_port = http.getsockname()[1], grpc.getsockname()[1]
        conf = root / "loki.yaml"
        conf.write_text(TEMPLATE.replace("__HTTP_PORT__", str(port))
                        .replace("__GRPC_PORT__", str(grpc_port))
                        .replace("__TEMP_ROOT__", str(root)))
        logpath = root / "loki.log"
        with logpath.open("w") as log:
            proc = subprocess.Popen([binary, f"-config.file={conf}"], stdout=log, stderr=log)
            try:
                wait_for_ready(port, proc)
                verify(port)
            except Exception:
                print(logpath.read_text()[-12000:], file=sys.stderr)
                raise
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
