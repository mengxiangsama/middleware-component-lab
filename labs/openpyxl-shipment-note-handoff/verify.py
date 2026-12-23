"""Keep long shipment notes exact in one small XLSX handoff."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest.mock import patch

from openpyxl import Workbook, load_workbook


LIMIT = 32767
SUMMARY = ("shipment", "mode", "note", "part_count")
PARTS = ("shipment", "part_no", "text")


def chunks(text):
    start = units = 0
    for i, char in enumerate(text):
        cost = 2 if ord(char) > 0xFFFF else 1
        if units + cost > LIMIT:
            yield text[start:i]
            start, units = i, 0
        units += cost
    if start < len(text):
        yield text[start:]


def plan(entries):
    summary, parts, seen = [SUMMARY], [PARTS], set()
    for shipment, note in entries:
        if not isinstance(shipment, str) or not shipment or len(shipment) > 100 or shipment in seen:
            raise ValueError("invalid or repeated shipment ID")
        if not isinstance(note, str):
            raise ValueError("note must be text")
        seen.add(shipment)
        segments = tuple(chunks(note))
        if len(segments) > 1:
            summary.append((shipment, "PARTS", None, len(segments)))
            parts.extend((shipment, i, text) for i, text in enumerate(segments, 1))
        else:
            summary.append((shipment, "INLINE", note or None, 0))
    return {"Shipments": summary, "Note Parts": parts}


def write_candidate(path, sheets):
    book = Workbook()
    try:
        book.remove(book.active)
        for title, rows in sheets.items():
            tab = book.create_sheet(title)
            for r, row in enumerate(rows, 1):
                for c, value in enumerate(row, 1):
                    cell = tab.cell(r, c, value)
                    if isinstance(value, str):
                        cell.data_type = "s"  # This is literal free text; never a formula.
        book.save(path)
    finally:
        book.close()


def verify_candidate(path, sheets):
    book = load_workbook(path, read_only=True, data_only=False)
    try:
        if book.sheetnames != list(sheets):
            raise ValueError("unexpected sheet layout")
        for title, expected in sheets.items():
            actual = []
            for row in book[title].iter_rows():
                if any(cell.data_type == "f" for cell in row):
                    raise ValueError("formula in literal export")
                actual.append(tuple(cell.value for cell in row))
            if actual != expected:
                raise ValueError(f"readback changed: {title}")
    finally:
        book.close()


def publish(target, entries):
    sheets = plan(entries)  # Freeze the expected rows before opening the workbook.
    with NamedTemporaryFile(dir=target.parent, prefix=".note-export-", suffix=".xlsx", delete=False) as temp:
        candidate = Path(temp.name)
    try:
        write_candidate(candidate, sheets)
        verify_candidate(candidate, sheets)
        os.replace(candidate, target)
    finally:
        candidate.unlink(missing_ok=True)


def demo(root):
    accepted = root / "accepted.xlsx"
    direct = root / "direct.xlsx"
    text = "中" * LIMIT + "尾"
    book = Workbook()
    book.active["A1"] = text
    book.save(direct)
    book.close()
    read = load_workbook(direct)
    try:
        assert read.active["A1"].value == text[:-1]
    finally:
        read.close()
    print("direct openpyxl cell: 32768 -> 32767, last character lost even after successful save")

    emoji_boundary = "字" * (LIMIT - 1) + "😀尾"
    assert [len(x.encode("utf-16-le")) // 2 for x in chunks(emoji_boundary)] == [LIMIT - 1, 3]
    publish(accepted, [("00042", "旧已验收")])
    previous = accepted.read_bytes()
    rows = [("00042", text), ("00043", emoji_boundary), ("00044", "中" * LIMIT),
            ("00045", ""), ("00046", "备注\n第二行 ")]
    original_writer = write_candidate

    def missing_last_part(path, expected):
        bad = dict(expected)
        bad["Note Parts"] = expected["Note Parts"][:-1]
        original_writer(path, bad)

    with patch(__name__ + ".write_candidate", missing_last_part):
        try:
            publish(accepted, rows)
        except ValueError as error:
            assert str(error) == "readback changed: Note Parts"
        else:
            raise AssertionError("candidate with a missing part was published")
    assert accepted.read_bytes() == previous
    assert not list(root.glob(".note-export-*"))
    publish(accepted, rows)
    read = load_workbook(accepted, read_only=True, data_only=False)
    try:
        assert read["Shipments"]["A2"].value == "00042"
        assert read["Shipments"]["C4"].value == "中" * LIMIT
        parts = list(read["Note Parts"].values)
        assert "".join(p[2] for p in parts[1:] if p[0] == "00042") == text
        assert "".join(p[2] for p in parts[1:] if p[0] == "00043") == emoji_boundary
    finally:
        read.close()
    assert not list(root.glob(".note-export-*"))
    print("missing part rejected, previous workbook preserved; corrected export fully reconstructs both long notes")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    with TemporaryDirectory(prefix="xlsx-shipment-notes-") as tmp:
        demo(Path(tmp))
