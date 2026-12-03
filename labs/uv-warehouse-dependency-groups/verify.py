import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


SOURCE = Path(__file__).resolve().parent


def run(uv, project, environment, *arguments):
    return subprocess.run(
        [uv, *arguments],
        cwd=project,
        env={
            **os.environ,
            "UV_DEFAULT_INDEX": "https://pypi.org/simple",
            "UV_PROJECT_ENVIRONMENT": str(project / environment),
            "UV_PYTHON": sys.executable,
            "UV_PYTHON_DOWNLOADS": "never",
            "UV_NO_PROGRESS": "1",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def require_success(result):
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    if result.stdout:
        print(result.stdout, end="", flush=True)


def verify(uv, project):
    lockfile = project / "uv.lock"
    initial_lock = lockfile.read_bytes()

    require_success(run(uv, project, "dev-env", "lock", "--check"))
    require_success(run(uv, project, "dev-env", "sync", "--locked"))
    require_success(run(uv, project, "dev-env", "run", "--no-sync", "python", "-B", "-m", "pytest", "-q"))

    require_success(run(uv, project, "run-env", "sync", "--locked", "--no-dev"))
    probe = (
        "import importlib.util, worker; "
        "assert importlib.util.find_spec('pytest') is None; "
        "print(f'runtime: HTTPX {worker.httpx.__version__}; pytest absent')"
    )
    require_success(run(uv, project, "run-env", "run", "--no-sync", "python", "-B", "-c", probe))

    manifest = project / "pyproject.toml"
    contents = manifest.read_text()
    manifest.write_text(contents.replace("httpx>=0.28,<1", "httpx>=0.28.1,<1", 1))
    drift = run(uv, project, "dev-env", "lock", "--check")
    if drift.returncode == 0 or "needs to be updated" not in drift.stderr:
        raise AssertionError(f"expected lock drift to fail: {drift.stderr}")
    if lockfile.read_bytes() != initial_lock:
        raise AssertionError("uv.lock was modified during verification")
    print("stale lock rejected; uv.lock unchanged", flush=True)


def main():
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("Install uv and run this script with Python 3.13.")
    if sys.version_info[:2] != (3, 13):
        raise SystemExit("Run this lab with Python 3.13.")

    with TemporaryDirectory(prefix="uv-warehouse-worker-") as directory:
        project = Path(directory)
        for name in ("pyproject.toml", "uv.lock", "worker.py", "test_worker.py"):
            shutil.copyfile(SOURCE / name, project / name)
        verify(uv, project)


if __name__ == "__main__":
    main()
