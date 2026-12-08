#!/usr/bin/env python3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import Thread
from unittest.mock import patch

import httpx

@contextmanager
def receiver(label):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            seen.append(self.path)
            body = json.dumps({"from": label, "shipment": "000042",
                               "units": 6 if label == "origin" else -1}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", seen
        finally:
            server.shutdown()
            worker.join(3)
            assert not worker.is_alive()

with receiver("origin") as (origin, origin_seen), receiver("proxy-sink") as (proxy, proxy_seen):
    url = origin + "/shipment/000042"
    # Only the test process environment is edited and restored. The stand-in does not forward.
    with patch.dict(os.environ, {"HTTP_PROXY": proxy, "http_proxy": proxy,
                                 "ALL_PROXY": proxy, "all_proxy": proxy,
                                 "HTTPS_PROXY": proxy, "https_proxy": proxy,
                                 "NO_PROXY": "", "no_proxy": ""}):
        with httpx.Client(timeout=3) as client:
            via_proxy = client.get(url)
        with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
            with httpx.Client(timeout=3) as client:
                excluded = client.get(url)
        with httpx.Client(timeout=3, trust_env=False) as client:
            explicit_test = client.get(url)

    assert via_proxy.status_code == excluded.status_code == explicit_test.status_code == 200
    assert via_proxy.json() == {"from": "proxy-sink", "shipment": "000042", "units": -1}
    expected = {"from": "origin", "shipment": "000042", "units": 6}
    assert excluded.json() == explicit_test.json() == expected
    assert proxy_seen == [url] and origin_seen == ["/shipment/000042", "/shipment/000042"]

print(f"HTTPX {httpx.__version__}; inherited_proxy_calls=1; no_proxy_origin=6; "
      "explicit_test_origin=6; actual_origin_calls=2; status_all_200")
