import os
from pathlib import Path
import signal
import subprocess
import sys

mode, file, marker = sys.argv[1:]
path, ack = Path(file), Path(marker)

if mode == "helper":
    def stop(_sig, _frame):
        ack.write_text(f"helper stopped: {os.getpid()}")
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    print("helper ready", flush=True)
    while True:
        signal.pause()

if mode == "slow":
    path.write_text("partial report\n")
    with subprocess.Popen(
        [sys.executable, "-B", __file__, "helper", file, marker],
        stdout=subprocess.PIPE, text=True,
    ) as helper:
        assert helper.stdout.readline().strip() == "helper ready"
        # Let this leader reap the helper on the normal group-TERM path.
        signal.signal(signal.SIGTERM, lambda *_: None)
        assert helper.wait() == 0
    raise SystemExit(2)

path.write_text("shipment,freight_cents\nS-101,120\n")
if mode == "failed":
    raise SystemExit(3)
