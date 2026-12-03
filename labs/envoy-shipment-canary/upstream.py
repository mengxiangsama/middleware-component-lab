"""Serve the same local shipment endpoint from two distinguishable versions."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys


class ShipmentHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_GET(self):
        if self.path != "/shipments/101":
            self.send_error(404)
            return

        body = json.dumps({
            "shipment": 101,
            "status": "READY",
            "version": self.server.version_name,
            "cohort_header_present": "X-Release-Cohort" in self.headers,
            "request_id": self.headers.get("X-Lab-Request-Id"),
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8081), ShipmentHandler) as server:
        server.version_name = sys.argv[1]
        server.serve_forever()
