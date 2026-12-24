"""Run an isolated real RocketMQ broker for startup-offset or tag-widening checks."""
import importlib.util
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
module = importlib.util.spec_from_file_location("isolated_broker", HERE.parent/"canal-rocketmq-shipment-replay"/"run.py")
broker = importlib.util.module_from_spec(module)
module.loader.exec_module(broker)
signal.signal(signal.SIGTERM, broker.interrupted)


def exercise(root, common, cp, env, names, bp):
    mode = sys.argv[2:]
    if mode not in ([], ["--tag-widen"]):
        raise ValueError("only --tag-widen is supported")
    with (root/"consumer-test.log").open("w+") as log:
        try:
            subprocess.run(common + ["-cp", cp, str(HERE/"StartOffsets.java"), names, str(bp)] + mode,
                           cwd=root, env=env, check=True, timeout=75, stdout=log, stderr=log)
        except BaseException:
            log.seek(0)
            print(log.read()[-4000:], file=sys.stderr)
            raise
        log.seek(0)
        for line in log:
            if line.startswith("Offsets "):
                print(line.rstrip())


if __name__ == "__main__":
    dist = Path(sys.argv[1]).resolve()
    if not (dist/"lib/rocketmq-broker-5.3.4.jar").is_file():
        raise SystemExit("Supply the official extracted RocketMQ 5.3.4 package")
    with tempfile.TemporaryDirectory(prefix="rocketmq-offset-start-") as temp:
        root = Path(temp)
        broker.run(dist, root, root/"broker", exercise=exercise)
