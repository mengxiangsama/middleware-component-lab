import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from xml.sax.saxutils import escape

from verify import exercise, report, rows


class Http:
    def __init__(self, port):
        self.endpoint = f"http://127.0.0.1:{port}/"
        self.opener = build_opener(ProxyHandler({}))

    def query(self, sql, format=None, params=None):
        settings = {f"param_{name}": value for name, value in (params or {}).items()}
        if format:
            settings["output_format_json_quote_64bit_integers"] = "0"
            settings["default_format"] = format
        request = Request(self.endpoint + "?" + urlencode(settings),
                          data=sql.encode(), method="POST")
        with self.opener.open(request, timeout=5) as response:
            return response.read().decode()


def main(binary, work):
    work.mkdir()
    (work / "users.xml").write_text("""<clickhouse>
      <profiles><default><max_threads>2</max_threads></default></profiles>
      <users><default><password></password><networks><ip>127.0.0.1</ip></networks>
         <profile>default</profile><quota>default</quota></default></users>
      <quotas><default/></quotas>
    </clickhouse>""")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (work / "config.xml").write_text(f"""<clickhouse>
      <listen_host>127.0.0.1</listen_host><http_port>{port}</http_port>
      <timezone>UTC</timezone><path>{escape(str(work))}/data/</path>
      <tmp_path>{escape(str(work))}/tmp/</tmp_path><users_config>users.xml</users_config>
      <background_pool_size>4</background_pool_size>
      <background_schedule_pool_size>4</background_schedule_pool_size>
      <merge_tree><number_of_free_entries_in_pool_to_execute_mutation>2</number_of_free_entries_in_pool_to_execute_mutation></merge_tree>
      <logger><level>warning</level><console>true</console></logger>
    </clickhouse>""")
    log_path = work / "server.log"
    db = Http(port)
    with log_path.open("wb") as log:
        process = subprocess.Popen([str(binary), "server", "--config-file", "config.xml"],
                                   cwd=work, stdout=log, stderr=subprocess.STDOUT,
                                   env=os.environ | {"CLICKHOUSE_WATCHDOG_ENABLE": "0"})
        try:
            for _ in range(80):
                if process.poll() is not None:
                    raise RuntimeError(f"Server exited: {process.returncode}")
                try:
                    if db.query("SELECT version()", "TSVRaw").strip() == "22.8.5.29":
                        break
                    raise RuntimeError("Unexpected server version")
                except URLError:
                    time.sleep(.25)
            else:
                raise RuntimeError("Server did not start")
            exercise(db)
            # Negative control: restore the previous report and show that
            # old Server accepts it but mislabels the rows.
            original = (report.replace("isNull(day)", "grouping(day) = 1")
                        .replace("day AS report_day",
                                 "if(grouping(day) = 1, NULL, day) AS report_day")
                        .replace("SETTINGS group_by_use_nulls = 1", ""))
            wrong = rows(db, original, page="home", start_day="2026-12-08",
                         end_day="2026-12-10")
            summary = [(r["grain"], r["report_day"], r["pv"]) for r in wrong]
            assert sorted(summary) == [("DAY", "1970-01-01", 8), ("PERIOD", None, 3),
                                       ("PERIOD", None, 5)], wrong
            print(f"Previous query accepted by 22.8 but mislabeled: {summary}")
        except Exception:
            print(log_path.read_text(errors="replace")[-8000:], file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def terminate(_signal, _frame):
    raise SystemExit(143)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
