from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Empty, Queue
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

TEMPLATE = Path(__file__).with_name("alertmanager.yml").read_text()
WEBHOOK = Queue()


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        WEBHOOK.put(body)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


def req(port, path, data=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        if data is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, body=json.dumps(data),
                         headers={"Content-Type": "application/json"})
        res = conn.getresponse()
        return res.status, res.read()
    finally:
        conn.close()


def eventually(check, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            value = check()
            if value:
                return value
        except OSError:
            pass
        time.sleep(0.05)
    raise AssertionError("expected Alertmanager state not reached")


def case(binary, amtool, webhook, guarded):
    missing_alerts = {"missing-target", "empty-target"}
    want_suppressed = {"east-target"} if guarded else {"east-target", *missing_alerts}
    want_delivered = {"west-target", *missing_alerts} if guarded else {"west-target"}
    now = datetime.now(timezone.utc)
    stamps = dict(startsAt=now.isoformat(),
                  endsAt=(now + timedelta(minutes=10)).isoformat())

    def alert(name, instance, warehouse=None):
        labels = {"alertname": name, "instance": instance}
        if warehouse is not None:
            labels["warehouse"] = warehouse
        return {"labels": labels, **stamps}

    payload = [alert("CarrierNetworkDown", "east-source", "east"),
               alert("CarrierNetworkDown", "unscoped-source"),
               alert("PackingBacklog", "east-target", "east"),
               alert("PackingBacklog", "west-target", "west"),
               alert("PackingBacklog", "missing-target"),
               alert("PackingBacklog", "empty-target", "")]

    with TemporaryDirectory(prefix="am-inhibit-lab-") as root:
        root = Path(root)
        cfg = root / "alertmanager.yml"
        config = TEMPLATE.replace("__WEBHOOK_PORT__", str(webhook))
        if not guarded:
            config = config.replace('  - \'warehouse=~".+"\'\n', "")
        cfg.write_text(config)
        subprocess.run([amtool, "check-config", cfg], stdout=subprocess.DEVNULL, check=True, timeout=5)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        logfile = root / "alertmanager.log"
        with logfile.open("w") as log:
            proc = subprocess.Popen([binary, f"--web.listen-address=127.0.0.1:{port}",
                                     "--cluster.listen-address=", f"--config.file={cfg}",
                                     f"--storage.path={root / 'data'}"],
                                    stdout=log, stderr=log)
            try:
                eventually(lambda: req(port, "/-/ready")[0] == 200 and proc.poll() is None, 7)
                status, body = req(port, "/api/v2/alerts", payload[:2])
                assert status == 200, (status, body)
                eventually(lambda: len(json.loads(req(port, "/api/v2/alerts")[1])) == 2, 5)
                status, body = req(port, "/api/v2/alerts", payload[2:])
                assert status == 200, (status, body)

                def statuses():
                    code, output = req(port, "/api/v2/alerts")
                    assert code == 200
                    records = {item["labels"]["instance"]: item for item in json.loads(output)}
                    targets = [row for row in records.values() if row["labels"]["alertname"] == "PackingBacklog"]
                    inhibited = {row["labels"]["instance"] for row in targets if row["status"]["inhibitedBy"]}
                    if len(targets) != 4 or inhibited != want_suppressed:
                        return None
                    return records

                records = eventually(statuses, 6)
                assert records["east-target"]["status"]["inhibitedBy"] == [records["east-source"]["fingerprint"]]
                if not guarded:
                    assert all(records[key]["status"]["inhibitedBy"] == [records["unscoped-source"]["fingerprint"]]
                               for key in missing_alerts)
                received = set()
                limit = time.monotonic() + 8
                while received != want_delivered and time.monotonic() < limit:
                    body = WEBHOOK.get(timeout=max(0.01, limit - time.monotonic()))
                    assert body["status"] == "firing"
                    names = {item["labels"]["instance"] for item in body["alerts"]}
                    assert names <= want_delivered and not names & received, names
                    received.update(names)
                assert received == want_delivered
                try:
                    raise AssertionError(("unexpected notification", WEBHOOK.get(timeout=1.5)))
                except Empty:
                    pass
                print(f"guarded={guarded}: inhibited={sorted(want_suppressed)}, delivered={sorted(received)}")
            except Exception:
                print(logfile.read_text(), file=sys.stderr)
                raise
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2)


if __name__ == "__main__":
    binary, amtool = (Path(path).resolve() for path in sys.argv[1:3])
    print(subprocess.check_output([binary, "--version"], stderr=subprocess.STDOUT,
                                  text=True, timeout=5).splitlines()[0])
    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            case(binary, amtool, server.server_port, guarded=False)
            case(binary, amtool, server.server_port, guarded=True)
        finally:
            server.shutdown()
            worker.join(timeout=2)
