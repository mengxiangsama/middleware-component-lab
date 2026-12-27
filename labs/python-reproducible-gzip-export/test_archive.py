from concurrent.futures import ThreadPoolExecutor
import gzip
import os
import hashlib
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from archive import compress_report

REPORT = b"shipment,freight_cents\nS-101,120\nS-102,80\n"


class ReportArchiveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = self.root / "report.csv"
        self.raw.write_bytes(REPORT)

    def test_header_defaults_change_binary_identity(self):
        a, b = self.root / "first.csv.gz", self.root / "second.csv.gz"
        for path, stamp in ((a, 1111111111), (b, 1111111112)):
            with gzip.GzipFile(filename=str(path), mode="wb", mtime=stamp) as stream:
                stream.write(REPORT)
        self.assertEqual(gzip.decompress(a.read_bytes()), REPORT)
        self.assertEqual(gzip.decompress(b.read_bytes()), REPORT)
        self.assertNotEqual(hashlib.sha256(a.read_bytes()).digest(), hashlib.sha256(b.read_bytes()).digest())
        self.assertTrue(a.read_bytes()[3] & 8)  # gzip FNAME header flag

    def test_identical_plain_bytes_produce_same_archive_on_pinned_runtime(self):
        a, b = self.root / "first.csv.gz", self.root / "other.csv.gz"
        compress_report(self.raw, a)
        renamed = self.raw.rename(self.root / "different-source.csv")
        compress_report(renamed, b)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(gzip.decompress(a.read_bytes()), REPORT)
        self.assertEqual(a.read_bytes()[4:8], b"\0" * 4)  # MTIME = 0
        self.assertEqual(a.read_bytes()[3] & 8, 0)         # no original filename

    def test_changed_business_payload_is_not_a_replay(self):
        a, b = self.root / "old.csv.gz", self.root / "new.csv.gz"
        compress_report(self.raw, a)
        next_value = REPORT.replace(b"S-102,80", b"S-102,81")
        self.raw.write_bytes(next_value)
        compress_report(self.raw, b)
        self.assertNotEqual(hashlib.sha256(a.read_bytes()).digest(), hashlib.sha256(b.read_bytes()).digest())
        self.assertEqual(gzip.decompress(b.read_bytes()), next_value)
        damaged = bytearray(b.read_bytes())
        damaged[-8] ^= 1  # corrupt trailer CRC, not the original business record
        with self.assertRaises(gzip.BadGzipFile):
            gzip.decompress(damaged)

    def test_failed_read_never_publishes_partial_manifest(self):
        output = self.root / "dispatch.csv.gz"
        prefix = REPORT.split(b"S-102")[0]

        def interrupt(source, stream, length):
            stream.write(source.read(len(prefix)))
            raise OSError("injected source read failure")

        with patch("archive.shutil.copyfileobj", interrupt):
            with self.assertRaisesRegex(OSError, "injected"):
                compress_report(self.raw, output)
        if output.exists():
            self.assertEqual(gzip.decompress(output.read_bytes()), prefix)
            self.fail("published a valid gzip with only S-101")
        self.assertEqual(set(self.root.iterdir()), {self.raw})
        compress_report(self.raw, output)
        self.assertEqual(gzip.decompress(output.read_bytes()), REPORT)
        print("interrupted=absent retry=S-101,S-102")

    def test_same_name_publishers_do_not_replace_winner(self):
        other = self.root / "correction.csv"
        other.write_bytes(REPORT.replace(b"S-102,80", b"S-102,81"))
        output = self.root / "dispatch.csv.gz"
        ready = Barrier(2, timeout=5)
        link = os.link

        def together(staged, final):
            self.assertFalse(output.exists())
            self.assertIn(gzip.decompress(staged.read_bytes()), (REPORT, other.read_bytes()))
            ready.wait()
            link(staged, final)

        def publish(source):
            try:
                compress_report(source, output)
            except FileExistsError:
                return None
            return source

        with patch("archive.os.link", together), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(publish, (self.raw, other)))
        winner, = [path for path in results if path is not None]
        self.assertEqual(gzip.decompress(output.read_bytes()), winner.read_bytes())
        self.assertEqual(set(self.root.iterdir()), {self.raw, other, output})
        print("same_name=1 published, 1 conflict, winner intact")
