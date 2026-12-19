from pathlib import Path
import subprocess
import tempfile
import unittest

from publish_csv import publish

HEADER = b"tracking_no,units\n"
A = b"000021,2\n"
B = b"000042,5\n"


def frame(data):
    return subprocess.run(["zstd", "-q", "-c", "--check"], input=data, capture_output=True,
                          check=True, timeout=5).stdout


class PublicationTest(unittest.TestCase):
    def test_pipeline_exit_and_old_report_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, target = root / "delivery.csv.zst", root / "current.csv"
            old = HEADER + b"000009,1\n"
            target.write_bytes(old)
            source.write_bytes(frame(HEADER + A) + frame(B)[:-2])
            command = r'zstd -q -d -c -- "$1" | awk -F, "NR>1 {n+=\$2} END {print n}"'
            unsafe = subprocess.run(["bash", "-c", command, "_", str(source)],
                                    capture_output=True, text=True, timeout=5)
            checked = subprocess.run(["bash", "-o", "pipefail", "-c", command, "_", str(source)],
                                     capture_output=True, text=True, timeout=5)
            self.assertEqual(0, unsafe.returncode)
            self.assertTrue(unsafe.stderr)
            self.assertNotEqual(0, checked.returncode)
            self.assertEqual(unsafe.stdout, checked.stdout)
            self.assertIn(int(checked.stdout), (2, 7))  # A complete first frame is observable.
            self.assertEqual(old, target.read_bytes())  # Test negative control never writes the switch.

            roster = {"000021": 2, "000042": 5}
            with self.assertRaisesRegex(ValueError, "decode did not finish"):
                publish(source, target, roster)
            self.assertEqual(old, target.read_bytes())

            source.write_bytes(frame(HEADER + A) + frame(b"000099,5\n"))
            subprocess.run(["zstd", "-q", "-t", "--", str(source)], check=True, timeout=5)
            with self.assertRaisesRegex(ValueError, "roster"):
                publish(source, target, roster)
            self.assertEqual(old, target.read_bytes())

            source.write_bytes(frame(HEADER + A) + frame(B))
            self.assertEqual(roster, publish(source, target, roster))
            self.assertEqual(HEADER + A + B, target.read_bytes())
            self.assertFalse(list(root.glob(".warehouse-*")))
            print(f"broken pipeline: ordinary exit=0, pipefail={checked.returncode}, stdout={checked.stdout.strip()}; "
                  "old 1 kept; clean wrong-waybill 7 rejected; correct two rows/7 published")


if __name__ == "__main__":
    unittest.main(verbosity=2)
