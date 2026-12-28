"""Keep long shipment notes exact in one small XLSX handoff."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest.mock import patch

from openpyxl import Workbook, load_workbook


LIMIT = 32767
MAX_LF = 253
SUMMARY = ("shipment", "mode", "note", "part_count")
PARTS = ("shipment", "part_no", "text")


def chunks(text):
    start = units = feeds = i = 0
    while i < len(text):
        # Keep CRLF together even when the length limit falls between the two.
        end = i + (2 if text.startswith("\r\n", i) else 1)
        cost = 2 if ord(text[i]) > 0xFFFF else end - i
        lf = int(text[end - 1] == "\n")
        if units + cost > LIMIT or feeds + lf > MAX_LF:
            yield text[start:i]
            start, units, feeds = i, 0, 0
        units += cost
        feeds += lf
        i = end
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
                if any(isinstance(cell.value, str) and cell.value.count("\n") > MAX_LF
                       for cell in row):
                    raise ValueError("too many line feeds")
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


def multiline(root):
    target = root / "lines.xlsx"
    edge = "行\n" * 253
    notes = [("001", edge), ("002", edge + "\n尾 "), ("003", "\n" * 507),
             ("004", "字" * (LIMIT - 1) + "😀" + edge + "\n末")]
    assert list(chunks("字" * (LIMIT - 1) + "\r\n")) == ["字" * (LIMIT - 1), "\r\n"]
    publish(target, notes)
    book = load_workbook(target, read_only=True)
    try:
        summary = list(book["Shipments"].values)[1:]
        parts = list(book["Note Parts"].values)[1:]
        assert summary[0] == ("001", "INLINE", edge, 0)
        for (key, source), row, expected in zip(notes[1:], summary[1:], [2, 3, 3], strict=True):
            assert row == (key, "PARTS", None, expected)
            rows = [item for item in parts if item[0] == key]
            assert [item[1] for item in rows] == list(range(1, expected + 1))
            assert "".join(item[2] for item in rows) == source
            for _, _, value in rows:
                assert value.count("\n") <= 253 and len(value.encode("utf-16-le")) <= 65534
    finally:
        book.close()
    previous = target.read_bytes()
    # Reproduce a bad planner. Equality on readback alone cannot detect this.
    with patch(__name__ + ".chunks", lambda note: iter([note])):
        try:
            publish(target, [notes[1]])
        except ValueError as error:
            assert str(error) == "too many line feeds"
        else:
            raise AssertionError("published a cell containing 254 line feeds")
    assert previous == target.read_bytes() and not list(root.glob(".note-export-*"))
    print("LF 253 inline, 254 -> 2 parts, 507 -> 3; mixed limits exact; invalid candidate rejected")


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
        multiline(Path(tmp))
