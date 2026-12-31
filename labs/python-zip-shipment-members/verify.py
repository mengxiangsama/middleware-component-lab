"""Reject ambiguous shipment archives before any report data is accepted."""
from collections import Counter
import csv
import io
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import warnings
import zipfile

CONTRACT = {"shipment.csv", "batch.json"}
OLD = b"tracking,units\n000021,2\n"
NEW = b"tracking,units\n000021,2\n000038,5\n"
META = b'{"batch":"B-01","rows":2}'


def unique_fields(pairs):
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError("duplicate batch field")
        fields[name] = value
    return fields


def import_batch(path):
    lines = read_lines(path, "B-01")
    return sorted(lines), sum(lines.values())


def read_lines(path, expected_batch, *, carrier=None):
    if not isinstance(expected_batch, str) or not expected_batch.strip():
        raise ValueError("missing expected batch")
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        counts = Counter(info.filename for info in entries)
        if any(count != 1 for count in counts.values()):
            raise ValueError("duplicate ZIP members")
        if counts.keys() != CONTRACT:
            raise ValueError("unexpected ZIP member list")
        for member in entries:
            mode = member.external_attr >> 16
            if member.is_dir() or stat.S_ISLNK(mode) or member.file_size > 32 * 1024:
                raise ValueError("unsupported ZIP member")
        contents = {member.filename: archive.read(member) for member in entries}
    meta = json.loads(contents["batch.json"], object_pairs_hook=unique_fields)
    # bool is an int subclass, and 1.0 also compares equal to 1.
    if not isinstance(meta, dict) or type(meta.get("rows")) is not int:
        raise ValueError("expected integer batch row count")
    rows = csv.DictReader(io.StringIO(contents["shipment.csv"].decode("utf-8")))
    if rows.fieldnames != ["tracking", "units"]:
        raise ValueError("unexpected CSV header")
    lines = {}
    for row in rows:
        name = row["tracking"]
        text = row["units"]
        if (set(row) != {"tracking", "units"} or not name or not name.strip() or name in lines
                or not text or not text.isascii() or not text.isdecimal()
                or not 1 <= int(text) < 2**63):
            raise ValueError("invalid shipment row")
        lines[name] = int(text)
    expected = {"batch": expected_batch, "rows": len(lines)}
    if carrier is not None:
        expected["carrier"] = carrier
    if meta != expected:
        raise ValueError("batch metadata does not match this exercise")
    return lines


def pack(path, members):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as target:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", UserWarning)
            for name, content in members:
                target.writestr(name, content)
        return [str(w.message) for w in caught]


def expect_rejected(path, text):
    try:
        import_batch(path)
    except ValueError as e:
        assert text in str(e), e
    else:
        raise AssertionError(f"unexpectedly imported {path.name}")


def main():
    print(f"Python {sys.version.split()[0]}")
    with TemporaryDirectory(prefix="shipment-zip-") as area:
        first = Path(area) / "single.zip"
        double = Path(area) / "ambiguous.zip"
        extra = Path(area) / "unexpected.zip"
        missing = Path(area) / "missing.zip"
        assert not pack(first, [("shipment.csv", NEW), ("batch.json", META)])
        assert import_batch(first) == (["000021", "000038"], 7)
        notes = pack(double, [("shipment.csv", OLD), ("shipment.csv", NEW), ("batch.json", META)])
        assert any("Duplicate name" in n for n in notes)
        with zipfile.ZipFile(double) as a:
            group = [x for x in a.infolist() if x.filename == "shipment.csv"]
            assert len(group) == 2
            assert [a.read(x) for x in group] == [OLD, NEW]
            assert a.read("shipment.csv") == NEW
        print("by name: last 7-unit report; by member: both the 2-unit and 7-unit versions exist")
        expect_rejected(double, "duplicate ZIP members")

        pack(extra, [("shipment.csv", NEW), ("batch.json", META), ("notes.txt", b"review")])
        pack(missing, [("shipment.csv", NEW)])
        expect_rejected(extra, "unexpected ZIP member list")
        expect_rejected(missing, "unexpected ZIP member list")
        print("strict import: exactly 000021 and 000038, 7 units; ambiguous or wrong manifest rejected")
    print("PASS")


if __name__ == "__main__":
    main()
