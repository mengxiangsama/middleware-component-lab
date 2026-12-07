import logging
from logging.handlers import WatchedFileHandler
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def run_case(program, handler_type, rule):
    with tempfile.TemporaryDirectory(prefix="logrotate-shipment-") as tmp:
        base = Path(tmp)
        live = base / "shipment.log"
        archive = base / "shipment.log.1"
        conf = base / "rotate.conf"
        state = base / "rotate.state"
        conf.write_text(f'"{live}" {{\n    rotate 2\n    nocompress\n    {rule}\n}}\n',
                        encoding="utf-8")
        log = logging.Logger("shipment", level=logging.INFO)
        handler = handler_type(live, encoding="utf-8")
        log.addHandler(handler)
        try:
            log.info("shipment-000021 state=accepted")
            original = live.stat().st_ino
            assert os.fstat(handler.stream.fileno()).st_ino == original
            subprocess.run([program, "-f", "-s", str(state), str(conf)],
                           check=True, capture_output=True, text=True, timeout=6)
            rotated = live.stat().st_ino
            assert (rotated != original) == rule.startswith("create")
            assert os.fstat(handler.stream.fileno()).st_ino == original
            log.info("shipment-000042 state=accepted")
            target = os.fstat(handler.stream.fileno()).st_ino
            old = archive.read_text(encoding="utf-8").splitlines()
            new = live.read_text(encoding="utf-8").splitlines()
            print(handler_type.__name__, rule, "inode changed:", rotated != original,
                  "writer on current:", target == rotated, "archive:", old, "current:", new)
            before = ["shipment-000021 state=accepted"]
            after = ["shipment-000042 state=accepted"]
            if rule.startswith("create") and handler_type is logging.FileHandler:
                assert target != rotated and old == before + after and new == []
            else:
                assert target == rotated and old == before and new == after
        finally:
            log.removeHandler(handler)
            handler.close()


def main():
    binary = shutil.which(os.environ.get("LOGROTATE_BIN", "logrotate"))
    if not binary:
        raise SystemExit("Set LOGROTATE_BIN to a local logrotate executable.")
    print(subprocess.check_output([binary, "--version"], text=True, timeout=5).splitlines()[0])
    run_case(binary, logging.FileHandler, "create 0600")
    run_case(binary, WatchedFileHandler, "create 0600")
    run_case(binary, logging.FileHandler, "copytruncate")


if __name__ == "__main__":
    main()
