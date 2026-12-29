"""Exercise the ZIP intake boundary with real compressed members."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from verify import OLD, import_batch, pack


class BatchContract(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.path = Path(area.name) / "incoming.zip"

    def ingest(self, metadata):
        pack(self.path, [("shipment.csv", OLD), ("batch.json", metadata)])
        return import_batch(self.path)

    def test_duplicate_keys(self):
        for fields in [b'"rows":2,"rows":1', b'"rows":1,"rows":1',
                       b'"rows":2,"ro\\u0077s":1', b'"rows":1,"batch":"B-01"']:
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "duplicate batch field"):
                self.ingest(b'{"batch":"B-01",' + fields + b'}')

    def test_strict_integer(self):
        for value in [b'true', b'1.0', b'1e0', b'"1"', b'null']:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "integer batch"):
                self.ingest(b'{"batch":"B-01","rows":' + value + b'}')

    def test_repair(self):
        with self.assertRaisesRegex(ValueError, "metadata does not match"):
            self.ingest(b'{"batch":"B-01","rows":2}')
        with self.assertRaisesRegex(ValueError, "duplicate batch field"):
            self.ingest(b'{"batch":"B-01","rows":2,"rows":1}')
        result = self.ingest(b'{"rows":1,"batch":"B-01"}')
        self.assertEqual(result, (["000021"], 2))
        print("corrected batch:", result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
