import errno
from contextlib import ExitStack
from pathlib import Path
import os
import resource
import subprocess
import sys
import tempfile
import unittest


def open_count():
    # /proc enumeration itself can briefly use a descriptor; compare like-for-like.
    return len(os.listdir("/proc/self/fd"))


def isolated_worker(root):
    parent_limit = resource.getrlimit(resource.RLIMIT_NOFILE)
    starting = open_count()
    soft = 32 if parent_limit[0] == resource.RLIM_INFINITY else min(32, parent_limit[0])
    if soft <= starting + 8:
        raise RuntimeError(f"not enough descriptors for this fixture: {starting=}, {soft=}")
    resource.setrlimit(resource.RLIMIT_NOFILE, (soft, parent_limit[1]))
    paths = [root / f"part-{i:03}.txt" for i in range(96)]
    try:
        with ExitStack() as scope:
            opened = 0
            for path in paths:
                try:
                    scope.enter_context(path.open())
                except OSError as error:
                    if error.errno != errno.EMFILE:
                        raise
                    break
                opened += 1
            else:
                raise AssertionError("all inputs opened despite the deliberate low limit")
        if open_count() != starting:
            raise AssertionError("file handles did not return to baseline")
        print(f"all-files-open path hit EMFILE after {opened} opens; handles returned to {starting}")

        rows = []
        peak = starting
        width = 4
        for start in range(0, len(paths), width):
            with ExitStack() as scope:
                inputs = [scope.enter_context(path.open()) for path in paths[start:start + width]]
                peak = max(peak, open_count())
                rows.extend(source.read().strip() for source in inputs)
        if rows != [str(i) for i in range(len(paths))] or open_count() != starting:
            raise AssertionError("incomplete results or open descriptors")
        if peak - starting != width:
            raise AssertionError((starting, peak))
        print(f"bounded batches processed {len(rows)} parts, at most {peak-starting} extra handles")
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, parent_limit)


class BatchTest(unittest.TestCase):
    def test_limit_and_batching_are_scoped_to_child(self):
        parent = resource.getrlimit(resource.RLIMIT_NOFILE)
        with tempfile.TemporaryDirectory() as area:
            root = Path(area)
            for i in range(96):
                (root / f"part-{i:03}.txt").write_text(f"{i}\n")
            worker = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(root)],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(worker.returncode, 0, worker.stderr)
            self.assertIn("hit EMFILE", worker.stdout)
            self.assertIn("96 parts", worker.stdout)
            print(worker.stdout, end="")
        self.assertEqual(resource.getrlimit(resource.RLIMIT_NOFILE), parent)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        isolated_worker(Path(sys.argv[2]))
    else:
        unittest.main(verbosity=2)
