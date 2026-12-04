import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bounded_export import run_export


class ExportTimeoutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.staged, self.final, self.marker = map(
            lambda name: root / name, ("staged.csv", "published.csv", "helper.marker")
        )

    def run_mode(self, mode, seconds):
        fixture = Path(__file__).with_name("fixture_export.py")
        argv = [sys.executable, "-B", str(fixture), mode, str(self.staged), str(self.marker)]
        run_export(argv, self.staged, self.final, seconds=seconds)

    def test_success_is_published(self):
        self.run_mode("ok", 3)
        self.assertEqual(self.final.read_text(), "shipment,freight_cents\nS-101,120\n")
        self.assertFalse(self.staged.exists())

    def test_timeout_stops_helper_and_keeps_existing_report(self):
        self.final.write_text("old report\n")
        with self.assertRaises(TimeoutError):
            self.run_mode("slow", 1)
        self.assertTrue(self.marker.read_text().startswith("helper stopped: "))
        self.assertEqual(self.final.read_text(), "old report\n")
        self.assertFalse(self.staged.exists())

    def test_nonzero_exit_does_not_publish(self):
        with self.assertRaises(subprocess.CalledProcessError) as stopped:
            self.run_mode("failed", 3)
        self.assertEqual(stopped.exception.returncode, 3)
        self.assertFalse(self.final.exists())
        self.assertFalse(self.staged.exists())
