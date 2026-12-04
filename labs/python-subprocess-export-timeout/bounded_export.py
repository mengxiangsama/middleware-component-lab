import os
from pathlib import Path
import signal
import subprocess


def signal_group(pgid: int, sig: signal.Signals) -> None:
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        pass


def run_export(argv: list[str], staged: Path, published: Path, *, seconds: float):
    """For a trusted Linux child that keeps its helpers in its dedicated group."""
    try:
        with subprocess.Popen(
            argv, start_new_session=True, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as process:
            try:
                stdout, stderr = process.communicate(timeout=seconds)
            except subprocess.TimeoutExpired as error:
                signal_group(process.pid, signal.SIGTERM)
                try:
                    process.communicate(timeout=1)
                except subprocess.TimeoutExpired:
                    signal_group(process.pid, signal.SIGKILL)
                    process.communicate(timeout=1)
                raise TimeoutError("export exceeded its time budget") from error
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, argv, stdout, stderr)
        os.replace(staged, published)
    finally:
        staged.unlink(missing_ok=True)
