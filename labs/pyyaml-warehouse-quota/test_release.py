from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest

import yaml

from quota import load_limits
from release import Quotas, publish


def files(east, west):
    return {"east": f"warehouses: {{east: {east}}}\n".encode(),
            "west": f"warehouses: {{west: {west}}}\n".encode()}


def picks(plan):
    return plan.pick("east", 40), plan.pick("west", 40)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="warehouse-picks-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Quotas(self.root)
        publish(self.root, 1, files(12, 30))
        self.old = self.store.reload()
        self.assertEqual(picks(self.old), (12, 30))

    def copy_bundle(self, revision, contents):
        # Simulate a deployment tool restoring files outside the guarded publisher.
        with TemporaryDirectory(dir=self.root) as tmp:
            publish(Path(tmp), revision, contents)
            for name in ("east.yaml", "west.yaml", "release.yaml"):
                (Path(tmp) / name).replace(self.root / name)

    def test_reload_continues_after_malformed_scalar_tags(self):
        cold = Quotas(self.root)
        rejected = 0
        for bad in ("!!bool 9", "!!timestamp bad", '!!float ""'):
            for location in ("revision", "east"):
                contents = files(bad if location == "east" else 18, 24)
                hashes = {name: sha256(data).hexdigest() for name, data in contents.items()}
                for name, data in contents.items():
                    (self.root / f"{name}.yaml").write_bytes(data)
                revision = bad if location == "revision" else "2"
                header = f"revision: {revision}\n" + yaml.safe_dump({"sha256": hashes})
                (self.root / "release.yaml").write_text(header, encoding="utf-8")
                for store in (self.store, cold):
                    with self.assertRaises(yaml.YAMLError):
                        store.reload()
                rejected += 1
                self.assertIs(self.store.snapshot(), self.old)
                self.assertEqual(picks(self.store.snapshot()), (12, 30))
                with self.assertRaises(RuntimeError):
                    cold.snapshot()

        self.copy_bundle(2, files("!!int 18", 24))
        for store in (self.store, cold):
            plan = store.reload()
            self.assertEqual(picks(plan), (18, 24))
            self.assertIs(store.reload(), plan)
        self.assertEqual(picks(self.old), (12, 30))
        self.assertEqual(rejected, 6)
        print("tags: rejected=6 retained=12/30 cold=blocked")
        print("repaired v2=18/24 replay=same in-flight=12/30")

    def test_partial_delivery_and_recovery(self):
        staged = self.root / "staged"
        staged.mkdir()
        publish(staged, 2, files(18, 24))
        (staged / "east.yaml").replace(self.root / "east.yaml")
        naive = tuple(load_limits(self.root / f"{w}.yaml")[w] for w in ("east", "west"))
        self.assertEqual(naive, (18, 30))  # 48 units, neither approved plan.
        cold = Quotas(self.root)
        for store in (self.store, cold):
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                store.reload()
        self.assertIs(self.store.snapshot(), self.old)
        with self.assertRaisesRegex(RuntimeError, "no usable"):
            cold.snapshot()

        # Even a prematurely copied manifest cannot authorize an old west file.
        (staged / "release.yaml").replace(self.root / "release.yaml")
        with self.assertRaisesRegex(ValueError, "west: digest mismatch"):
            self.store.reload()
        self.assertIs(self.store.snapshot(), self.old)
        (staged / "west.yaml").replace(self.root / "west.yaml")
        for store in (self.store, cold):
            self.assertEqual(picks(store.reload()), (18, 24))
        print("PASS partial: separate files=18/30, active=12/30, cold blocked, repaired=18/24")

    def test_invalid_files_even_with_matching_hashes(self):
        # Bypass publisher validation to exercise receiver-side business checks.
        for bad in ({"east": b"warehouses: {east: 18}"},
                    files(0, 24), files(101, 24), files("true", 24),
                    files("1:20", 24), files("012", 24), files("0x50", 24),
                    dict(files(18, 24), east=b"warehouses: {west: 18}"),
                    dict(files(18, 24), east=b"warehouses: {east: 18, east: 50}"),
                    dict(files(18, 24), west=b"\xff"),
                    dict(files(18, 24), extra=b"warehouses: {extra: 1}")):
            with self.subTest(files=bad):
                with self.assertRaises((ValueError, yaml.YAMLError)):
                    publish(self.root, 2, bad)
                header = {"revision": 2, "sha256": {}}
                for name, data in bad.items():
                    (self.root / f"{name}.yaml").write_bytes(data)
                    header["sha256"][name] = sha256(data).hexdigest()
                (self.root / "release.yaml").write_text(yaml.safe_dump(header), encoding="utf-8")
                with self.assertRaises((ValueError, yaml.YAMLError)):
                    self.store.reload()
                self.assertIs(self.store.snapshot(), self.old)
        self.copy_bundle(2, files(18, 24))
        (self.root / "west.yaml").unlink()
        with self.assertRaises(FileNotFoundError):
            self.store.reload()
        self.assertIs(self.store.snapshot(), self.old)
        print("PASS validation: missing, extra, misplaced, duplicate, invalid units/encoding rejected, active=12/30")

    def test_decimal_limits_and_revision(self):
        self.assertEqual(yaml.safe_load("1:20"), 80)  # No change to the default loader.
        path = self.root / "east.yaml"
        for literal in ("1:20", "012", "0x50", "1_2", "+12"):
            path.write_bytes(files(literal, 30)["east"])
            with self.assertRaises(ValueError):
                load_limits(path)
        publish(self.root, 1, files(12, 30))
        header = self.root / "release.yaml"
        data = header.read_text(encoding="utf-8")
        header.write_text(data.replace("revision: 1", "revision: 1:20"), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.reload()
        self.assertIs(self.store.snapshot(), self.old)
        print("PASS decimal: ambiguous integer forms and revision rejected, active=12/30")

    def test_version_and_immutable_request(self):
        self.assertIs(self.store.reload(), self.old)
        self.assertEqual(self.old.pick("east", 3), 3)
        with self.assertRaises(KeyError):
            self.old.pick("unknown", 40)
        with self.assertRaises(TypeError):
            self.old.limits["east"] = 80
        with self.assertRaises(TypeError):
            self.old.digests["east"] = "changed"
        for revision in (True, 0, "2"):
            with self.assertRaises(ValueError):
                publish(self.root, revision, files(18, 24))
        with self.assertRaisesRegex(ValueError, "conflicting release"):
            publish(self.root, 1, files(18, 24))
        self.assertEqual(picks(Quotas(self.root).reload()), (12, 30))
        self.copy_bundle(1, files(18, 24))
        with self.assertRaisesRegex(ValueError, "conflicting release"):
            self.store.reload()
        self.assertIs(self.store.snapshot(), self.old)
        publish(self.root, 2, files(18, 24))
        self.assertEqual(picks(self.store.reload()), (18, 24))
        print("PASS replay: identical snapshot reused, same-version change rejected, unknown warehouse blocked")

    def test_replay_repairs_interrupted_delivery(self):
        # A directory at the second destination forces a real replace failure.
        west = self.root / "west.yaml"
        header = (self.root / "release.yaml").read_bytes()
        west.unlink()
        west.mkdir()
        with self.assertRaises(OSError):
            publish(self.root, 2, files(18, 24))
        self.assertEqual((self.root / "release.yaml").read_bytes(), header)
        self.assertEqual(load_limits(self.root / "east.yaml"), {"east": 18})
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.store.reload()
        self.assertIs(self.store.snapshot(), self.old)
        west.rmdir()
        publish(self.root, 1, files(12, 30))
        self.assertIs(self.store.reload(), self.old)
        self.assertEqual(picks(Quotas(self.root).reload()), (12, 30))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ["east.yaml", "release.yaml", "west.yaml"])
        print("PASS repair: west replace failed, manifest unchanged, original replayed, live and fresh=12/30")

    def test_in_flight_request(self):
        first_read, switched = Event(), Event()

        def picking():
            pinned = self.store.snapshot()
            east = pinned.pick("east", 40)
            first_read.set()
            self.assertTrue(switched.wait(5))
            return (east, pinned.pick("west", 40)), (east, self.store.snapshot().pick("west", 40))

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(picking)
            try:
                self.assertTrue(first_read.wait(5))
                publish(self.root, 2, files(18, 24))
                self.assertEqual(picks(self.store.reload()), (18, 24))
            finally:
                switched.set()
            pinned, mixed = future.result(timeout=5)
        self.assertEqual((pinned, mixed), ((12, 30), (12, 24)))
        self.assertEqual(picks(self.store.snapshot()), (18, 24))
        print("PASS request: reread=12/24, pinned=12/30, new=18/24")

    def test_old_reload_finishes_last(self):
        ready, resume = Event(), Event()

        class PausedReader(Quotas):
            def _read_candidate(self):
                plan = super()._read_candidate()
                if plan.revision == 2:
                    ready.set()
                    if not resume.wait(5):
                        raise TimeoutError("test did not release reader")
                return plan

        store = PausedReader(self.root)
        store.reload()
        publish(self.root, 2, files(18, 24))
        with ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(store.reload)
            try:
                self.assertTrue(ready.wait(5))
                publish(self.root, 3, files(9, 21))
                current = store.reload()
            finally:
                resume.set()
            with self.assertRaisesRegex(ValueError, "stale release"):
                delayed.result(timeout=5)
        self.assertIs(store.snapshot(), current)
        self.assertEqual(picks(current), (9, 21))
        # Document the in-memory fence: a fresh store cannot detect a whole-directory rollback.
        with self.assertRaisesRegex(ValueError, "stale release"):
            publish(self.root, 1, files(12, 30))
        self.assertEqual(Quotas(self.root).reload().revision, 3)
        self.copy_bundle(1, files(12, 30))
        with self.assertRaisesRegex(ValueError, "stale release"):
            store.reload()
        check = ("import sys; from pathlib import Path; from release import Quotas; "
                 "print(Quotas(Path(sys.argv[1])).reload().revision)")
        result = subprocess.run([sys.executable, "-B", "-c", check, str(self.root)],
                                cwd=Path(__file__).resolve().parent, capture_output=True,
                                check=True, text=True, timeout=10)
        self.assertEqual(result.stdout.strip(), "1")
        self.assertEqual(store.snapshot().revision, 3)
        print("PASS late reload: delayed v2 rejected, active=v3 9/21, new process accepted restored v1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
