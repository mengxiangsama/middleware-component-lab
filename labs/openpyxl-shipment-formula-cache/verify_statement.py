"""Use real XLSX files. Only the cached formula value is injected into the fixture."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import openpyxl

from statement import HEADER, reconcile, validate
from verify import manufacture_cached_fixture


def verify(root):
    path = root / "batch.xlsx"
    stale = root / "stale.xlsx"
    approved = [("000123", 7, 2), ("123", 4, 3)]
    first = ("000123", 7, 2, "=B2*C2")
    last = ("123", 4, 3, 12)

    def save(*rows, header=HEADER):
        with closing(openpyxl.Workbook()) as book:
            book.active.append(header)
            for row in rows:
                book.active.append(row)
            book.save(path)

    def rejected(prefix, manifest=approved):
        try:
            reconcile(path, manifest)
        except ValueError as exc:
            assert str(exc).startswith(prefix), exc
            return
        raise AssertionError("invalid statement passed")

    save(("000123", 2, 7, 14), last)
    with closing(openpyxl.load_workbook(path)) as book:
        assert validate(book.active, 2) == ("000123", 14, "literal checked")
    rejected("B2:")
    print("same 14 cents, swapped inputs rejected at B2")

    save(first, ("123", 4, 5, 20))
    rejected("C3:")
    save(first, ("123", 4, 3, 11))
    rejected("D3:")
    save(first, ("123", "=2+2", 3, 12))
    rejected("B3:")
    save(first, first)
    rejected("A3:")
    save(first)
    rejected("missing")
    save(first, last, header=("shipment_id", "unit_cost_cents", "quantity", "total_cents"))
    rejected("unexpected layout")
    print("late mismatch, input formula, duplicate, missing and reordered columns blocked")

    save(first, last)
    rejected("invalid approved", approved + [last[:3]])
    manufacture_cached_fixture(path, stale)
    with closing(openpyxl.load_workbook(stale, data_only=True)) as book:
        assert book.active["D2"].value == 10
    expected = [("000123", 14), ("123", 12)]
    assert reconcile(stale, approved) == expected
    save(last, ("000123", 7, 2, 14))
    assert reconcile(path, reversed(approved)) == expected
    print("cached=10 recomputed=14; 000123 and 123 distinct; corrected total=26; replay stable")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with TemporaryDirectory() as tmp:
        verify(Path(tmp))
