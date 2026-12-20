import csv
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

TOKEN = re.compile(r"[A-Za-z0-9-]{1,40}")
HEADER = ["parcel", "tracking_action", "tracking_number"]


def apply_patch(path, current):
    candidate = current.copy()
    seen = set()
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.reader(file, strict=True)
        if next(reader, None) != HEADER:
            raise ValueError("unexpected header")
        for row in reader:
            if len(row) != 3:
                raise ValueError("unexpected row width")
            parcel, action, tracking = row
            if parcel not in current or parcel in seen:
                raise ValueError("unknown or duplicate parcel")
            seen.add(parcel)
            if action == "KEEP" and tracking == "":
                continue
            if action == "CLEAR" and tracking == "":
                candidate[parcel] = None
            elif action == "SET" and TOKEN.fullmatch(tracking):
                candidate[parcel] = tracking
            else:
                raise ValueError("invalid tracking action or payload")
    return candidate


class TrackingCsvTest(unittest.TestCase):
    def test_quote_notnull_wire_and_reader(self):
        report = io.StringIO(newline="")
        csv.writer(report, quoting=csv.QUOTE_NOTNULL).writerows([["P1", None], ["P2", ""]])
        wire = report.getvalue()
        self.assertEqual(wire, '"P1",\r\n"P2",""\r\n')
        old_default = list(csv.reader(io.StringIO(wire, newline="")))
        self.assertEqual(old_default, [["P1", ""], ["P2", ""]])
        paired = list(csv.reader(io.StringIO(wire, newline=""), quoting=csv.QUOTE_NOTNULL))
        if sys.version_info[:2] == (3, 12):
            self.assertEqual(paired, old_default)
        else:
            self.assertEqual(paired, [["P1", None], ["P2", ""]])
        print("wire encodes two forms; default reader:", old_default, "QUOTE_NOTNULL reader:", paired)

    def test_explicit_actions_and_failed_batch(self):
        original = {"P1": "000042", "P2": "000043", "P3": "000044"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tracking.csv"
            with path.open("w", encoding="utf-8", newline="") as file:
                csv.writer(file).writerows(
                    [HEADER, ["P1", "KEEP", ""], ["P2", "CLEAR", ""], ["P3", "SET", "000007"]])
            expected = {"P1": "000042", "P2": None, "P3": "000007"}
            self.assertEqual(apply_patch(path, original), expected)
            self.assertEqual(apply_patch(path, expected), expected)
            for bad in ("P3,SET,", "P3,CLEAR,000009", "P3,,", "P1,CLEAR,", "PX,CLEAR,", "P3,KEEP"):
                path.write_text(",".join(HEADER) + "\nP1,KEEP,\nP2,CLEAR,\n" + bad + "\n",
                                encoding="utf-8")
                with self.assertRaises(ValueError):
                    apply_patch(path, original)
                self.assertEqual(original, {"P1": "000042", "P2": "000043", "P3": "000044"})
            print("explicit KEEP 000042 / CLEAR None / SET 000007; invalid batch leaves old view")


if __name__ == "__main__":
    unittest.main()
