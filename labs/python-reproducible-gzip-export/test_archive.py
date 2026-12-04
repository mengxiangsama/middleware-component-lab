import gzip
import hashlib
from pathlib import Path
import tempfile
import unittest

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
