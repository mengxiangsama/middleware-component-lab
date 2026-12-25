from collections import Counter
import csv
import io
import re

FIELDS = ("订单编号", "明细编号", "SKU", "件数", "备注")
PARENT = "1234567890123456789"
MISSING, EXTRA = object(), object()


def parse(payload):
    with io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8-sig", newline="") as text:
        reader = csv.DictReader(text, restval=MISSING, restkey=EXTRA, strict=True)
        header = reader.fieldnames or []
        if Counter(header) != Counter(FIELDS):
            raise ValueError("invalid header")
        staged = {}
        for row in reader:
            if EXTRA in row or any(row[k] is MISSING for k in FIELDS):
                raise ValueError("invalid row width")
            order, line, sku, count = (row[k] for k in FIELDS[:4])
            if not re.fullmatch(r"[0-9]{19}", order) or not re.fullmatch(re.escape(order) + r"-[1-9][0-9]*", line):
                raise ValueError("invalid ID")
            if not sku or not re.fullmatch(r"[1-9][0-9]{0,5}", count):
                raise ValueError("invalid item")
            if line in staged:
                raise ValueError("duplicate line")
            staged[line] = (order, sku, int(count), row["备注"])
        return staged


def reconcile(payload, manifest):
    """Require a nonempty, independently frozen list of (order, line, SKU, units)."""
    staged = parse(payload)
    expected = Counter(manifest)
    actual = Counter((order, line, sku, units)
                     for line, (order, sku, units, _) in staged.items())
    if not expected or actual != expected:
        raise ValueError("shipment mismatch")
    return staged


def encode(header, rows):
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(header)
    writer.writerows(rows)
    return text.getvalue().encode("utf-8-sig")


def main():
    rows = [(PARENT, PARENT+"-1", "SKU-002", "2", "东仓,加急\n人工复核"),
            (PARENT, PARENT+"-2", "SKU-009", "5", "先出库")]
    dup = ("订单编号", "订单编号", *FIELDS[2:])
    raw = encode(dup, rows)
    naive = next(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True))
    assert naive["订单编号"] == PARENT+"-1"
    print("DictReader strict still overwrites repeated header:", naive["订单编号"])
    reordered = (2, 4, 1, 0, 3)
    accepted = encode([FIELDS[i] for i in reordered], [[row[i] for i in reordered] for row in rows])
    table = parse(accepted)
    assert table == {PARENT+"-1": (PARENT, "SKU-002", 2, rows[0][-1]),
                     PARENT+"-2": (PARENT, "SKU-009", 5, rows[1][-1])}
    print("preserved separate line IDs, SKU/units and literal parent; total", sum(x[2] for x in table.values()))
    published = {"previous": ("X", "SKU-009", 1, "")}
    for payload, expected in (
        (raw, "invalid header"),
        (encode(FIELDS[:-1], rows), "invalid header"),
        (encode(FIELDS, [rows[0], rows[1][:-1]]), "invalid row width"),
        (encode(FIELDS, [rows[0], (*rows[1], "extra")]), "invalid row width"),
        (encode(FIELDS, [rows[0], rows[0]]), "duplicate line"),
    ):
        try:
            published = parse(payload)
        except ValueError as exc:
            assert str(exc) == expected, (expected, exc)
        else:
            raise AssertionError(expected)
        assert list(published) == ["previous"]
    print("duplicate/missing header, short/long row, repeated line rejected; previous batch unchanged")

    manifest = [(PARENT, PARENT+"-1", "SKU-002", 2),
                (PARENT, PARENT+"-2", "SKU-009", 5)]
    swapped = [(*row[:2], rows[1-i][2], *row[3:]) for i, row in enumerate(rows)]
    redistributed = [(*row[:3], units, row[4]) for row, units in zip(rows, ("3", "4"))]
    for batch, expected in (
        ([], manifest),
        (rows[:1], manifest),
        (swapped, manifest),
        (redistributed, manifest),
        (rows, manifest[:1]),
        (rows, manifest + manifest[:1]),
        ([], []),
    ):
        raw = encode(FIELDS, batch)
        assert len(parse(raw)) == len(batch)
        try:
            published = reconcile(raw, expected)
        except ValueError as exc:
            assert str(exc) == "shipment mismatch"
        else:
            raise AssertionError("published an unconfirmed batch")
        assert list(published) == ["previous"]
    print("7 mismatches rejected; previous batch unchanged")
    published = reconcile(accepted, manifest)
    assert published == table == reconcile(encode(FIELDS, rows[::-1]), manifest)
    print("corrected batch and reordered replay: 2 lines, 7 units")


if __name__ == "__main__":
    main()
