"""Check the gap between an accepted OCI manifest and Linux execve.

Only writes and executes artifacts assembled from the pinned fixture in this lab.
It does not extract or execute untrusted image layers and is not a container runtime.
"""
import errno
import gzip
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlencode, urljoin
from urllib.request import ProxyHandler, Request, build_opener

from platform_gate import NoRedirect, digest, verify
from verify import CONFIG, LAYER, MANIFEST, REPO, desc, encode, run


def run_direct(path, *args):
    return subprocess.run([str(path), *args], cwd=path.parent, capture_output=True, text=True, timeout=8)


def expect_errno(path, error, *args):
    try:
        result = run_direct(path, *args)
    except OSError as exc:
        if exc.errno != error:
            raise AssertionError(f"{path.name}: expected {errno.errorcode[error]}, got {exc}") from exc
    else:
        raise AssertionError(f"{path.name}: started unexpectedly (return code {result.returncode}); "
                             "use an x86_64 Linux host without cross-arch emulation")


def machine(path):
    env = dict(os.environ, LC_ALL="C")
    header = subprocess.check_output(["readelf", "-h", str(path)], text=True, env=env, timeout=5)
    return next(line.partition(":")[2].strip() for line in header.splitlines() if "Machine:" in line)


def exercise(base, root, native, foreign):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    prefix = f"/v2/{REPO}"

    def http(method, suffix, body=None, content=None):
        headers = {"Content-Type": content} if content else {}
        return opener.open(Request(base + suffix, headers=headers, data=body, method=method), timeout=12)

    def blob(data):
        with http("POST", prefix + "/blobs/uploads/", b"") as res:
            assert res.status == 202
            location = urljoin(base, res.headers["Location"])
        assert location.startswith(base + prefix + "/blobs/uploads/")
        suffix = location[len(base):] + ("&" if "?" in location else "?")
        with http("PUT", suffix + urlencode({"digest": digest(data)}), data,
                  "application/octet-stream") as res:
            assert res.status == 201 and res.headers["Docker-Content-Digest"] == digest(data)

    assert "X86-64" in machine(native).upper() and machine(foreign) == "AArch64"
    body = b'printf "entry=started\\n"\nexec ./helper --version\n'
    native_bytes, foreign_bytes = native.read_bytes(), foreign.read_bytes()
    fixtures = (
        ("start-good", b"#!/bin/sh\n" + body, 0o755, native_bytes, None),
        ("start-foreign-helper", b"#!/bin/sh\n" + body, 0o755, foreign_bytes, None),
        ("start-crlf", b"#!/bin/sh\r\n" + body, 0o755, native_bytes, errno.ENOENT),
        ("start-no-shebang", body, 0o755, native_bytes, errno.ENOEXEC),
        ("start-no-permission", b"#!/bin/sh\n" + body, 0o644, native_bytes, errno.EACCES),
    )
    for tag, script, mode, helper, entry_error in fixtures:
        original_files = {"main.sh": (script, mode), "helper": (helper, 0o755)}
        files = io.BytesIO()
        with tarfile.open(fileobj=files, mode="w") as tar:
            for name, (data, permissions) in original_files.items():
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), permissions
                tar.addfile(info, io.BytesIO(data))
        raw_layer = files.getvalue()
        compressed = gzip.compress(raw_layer, mtime=0, compresslevel=1)
        config = encode(dict(os="linux", architecture="amd64", config={"Entrypoint": ["/main.sh"]},
                             rootfs=dict(type="layers", diff_ids=[digest(raw_layer)])))
        blob(compressed)
        blob(config)
        manifest = encode(dict(schemaVersion=2, mediaType=MANIFEST,
                               config=desc(config, CONFIG), layers=[desc(compressed, LAYER)]))
        with http("PUT", prefix + "/manifests/" + tag, manifest, MANIFEST) as res:
            assert res.status == 201 and res.headers["Docker-Content-Digest"] == digest(manifest)
        selected = verify(base, REPO, tag, "linux", "amd64")
        assert selected["manifest_digest"] == digest(manifest)
        assert selected["config_digest"] == digest(config)

        scratch = root / tag
        scratch.mkdir()
        with http("GET", prefix + "/blobs/" + digest(compressed)) as res:
            downloaded = res.read(len(compressed) + 1)
        assert len(downloaded) == len(compressed) and digest(downloaded) == digest(compressed)
        unpacked = gzip.decompress(downloaded)
        assert digest(unpacked) == digest(raw_layer)
        with tarfile.open(fileobj=io.BytesIO(unpacked), mode="r:") as tar:
            assert tar.getnames() == list(original_files)
            for name, (data, permissions) in original_files.items():
                member = tar.getmember(name)
                assert member.isfile() and member.size == len(data) and member.mode == permissions
                content = tar.extractfile(member).read()
                assert content == data
                path = scratch / name  # only the fixed, explicitly named fixture paths
                path.write_bytes(content)
                path.chmod(permissions)

        app = scratch / "main.sh"
        if entry_error is not None:
            expect_errno(app, entry_error)
            if tag == "start-crlf":
                # Explicit shell invocation is not the direct ENTRYPOINT check.
                forced_shell = subprocess.run(["/bin/sh", str(app)], cwd=scratch,
                                              capture_output=True, text=True, timeout=8)
                assert forced_shell.returncode == 0 and "entry=started" in forced_shell.stdout
            print(f"{tag}: linux/amd64 metadata PASS; entry failed {errno.errorcode[entry_error]}")
            continue

        executed = run_direct(app)
        assert "entry=started" in executed.stdout
        if tag == "start-foreign-helper":
            assert machine(scratch / "helper") == "AArch64"
            expect_errno(scratch / "helper", errno.ENOEXEC, "--version")
            assert executed.returncode != 0 and " 3.0.0" not in executed.stdout
            print(f"{tag}: metadata PASS; entry starts; aarch64 helper ENOEXEC; shell exit={executed.returncode}")
        else:
            assert executed.returncode == 0 and executed.stdout.rstrip().endswith(" 3.0.0"), executed
            print(f"{tag}: metadata PASS; entry starts; amd64 helper v3.0.0; exit=0")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    native, foreign = (Path(p).resolve() for p in sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="registry-runtime-") as directory:
        root = Path(directory)
        run(native, root, extra=lambda base: exercise(base, root, native, foreign))
