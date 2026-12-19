"""Isolated 22.8 server. Queries use the container's local client and no exposed ports."""
from pathlib import Path
import signal
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clickhouse-visit-pv-uv"))
from verify_docker import Client, verify
from verify_server import terminate


class ExternalClient(Client):
    def _send(self, args, data):
        command = ["docker", "exec", "-i", self.container, "clickhouse-client", "--host=127.0.0.1",
                   "--max_threads=2", "--output_format_json_quote_64bit_integers=0", *args]
        reply = subprocess.run(command, input=data.encode("utf-8"), capture_output=True,
                               check=True, timeout=30)
        return reply.stdout.decode("utf-8")

    def query(self, sql, format=None, params=None):
        header, separator, data = sql.partition("\n")
        if header.startswith("INSERT INTO ") and header.endswith(" FORMAT JSONEachRow") and separator:
            # The archived report can be much larger than a command-line argument.
            return self._send(["--query", header], data + "\n")
        return super().query(sql, format, params)

    def checked_query(self, sql, structure, data, params):
        return self._send([
            "--param_from_ms=" + str(params["from_ms"]), "--param_to_ms=" + str(params["to_ms"]),
            "--query", sql + "\nFORMAT JSONEachRow", "--external", "--file=-",
            "--name=checked_input", "--format=JSONEachRow", "--structure=" + structure,
        ], data)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    signal.signal(signal.SIGTERM, terminate)
    from verify_attribution import run as live
    from verify_closed_report import run as sealed
    from verify_checked import run as checked
    for exercise in (live, sealed, checked):
        verify(lambda db: exercise(ExternalClient(db.container)))
