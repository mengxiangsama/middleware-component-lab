import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

PACKAGE = "warehouse_rules_demo"
VERSION = "0.1"
WHEEL = f"{PACKAGE}-{VERSION}-py3-none-any.whl"


def wheel(directory, warehouse):
    directory.mkdir()
    info = f"{PACKAGE}-{VERSION}.dist-info"
    contents = {
        f"{PACKAGE}/__init__.py": f"WAREHOUSE = {warehouse!r}\n".encode(),
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {PACKAGE}\nVersion: {VERSION}\n\n".encode(),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: warehouse-lab\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = [
        f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')},{len(data)}"
        for name, data in contents.items()
    ]
    record.append(f"{info}/RECORD,,")
    contents[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode()
    target = directory / WHEEL
    with zipfile.ZipFile(target, "w") as archive:
        for name, data in contents.items():
            archive.writestr(zipfile.ZipInfo(name), data)
    return target


def install(location, requirements, target, *, check_hash):
    env = {key: value for key, value in os.environ.items() if not key.startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    mode = ["--require-hashes"] if check_hash else []
    args = [
        sys.executable, "-B", "-m", "pip", "--disable-pip-version-check", "--no-cache-dir",
        "install", "--no-index", "--find-links", str(location), "--target", str(target),
        "--no-compile", *mode, "-r", str(requirements),
    ]
    return subprocess.run(args, capture_output=True, text=True, env=env, timeout=12)


def installed_value(target):
    script = "import sys; sys.path.insert(0, sys.argv[1]); from warehouse_rules_demo import WAREHOUSE; print(WAREHOUSE)"
    return subprocess.check_output([sys.executable, "-I", "-B", "-c", script, str(target)],
                                   text=True, timeout=5).strip()


class WheelIntegrityTest(unittest.TestCase):
    def test_exact_distribution_bytes_are_pinned(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            expected = wheel(root / "approved", "HZ-A")
            different = wheel(root / "different-build", "HZ-B")
            self.assertEqual(expected.name, different.name)
            digest = hashlib.sha256(expected.read_bytes()).hexdigest()
            self.assertNotEqual(digest, hashlib.sha256(different.read_bytes()).hexdigest())
            version_only = root / "version.txt"
            locked = root / "locked.txt"
            version_only.write_text(f"{PACKAGE}=={VERSION}\n")
            locked.write_text(f"{PACKAGE}=={VERSION} --hash=sha256:{digest}\n")

            result = install(different.parent, version_only, root / "version-target", check_hash=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(installed_value(root / "version-target"), "HZ-B")

            result = install(different.parent, locked, root / "rejected-target", check_hash=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("DO NOT MATCH THE HASHES", result.stderr)
            self.assertFalse((root / "rejected-target" / PACKAGE).exists())

            result = install(expected.parent, locked, root / "approved-target", check_hash=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(installed_value(root / "approved-target"), "HZ-A")
            print("version pin accepted HZ-B; locked wheel rejected it and installed only HZ-A")


if __name__ == "__main__":
    unittest.main(verbosity=2)
