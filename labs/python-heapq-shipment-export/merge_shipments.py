"""Merge already-sorted warehouse CSV streams and publish only a complete report."""

import csv
import heapq
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path

HEADER = ("shipped_at", "shipment_id", "freight_cents")


def sorted_rows(source, name):
    reader = csv.reader(source)
    if tuple(next(reader, ())) != HEADER:
        raise ValueError(f"{name}: unexpected CSV header")
    previous = None
    for line, values in enumerate(reader, 2):
        if len(values) != 3 or not values[1]:
            raise ValueError(f"{name}:{line}: invalid shipment row")
        raw_time, shipment_id, raw_freight = values
        shipped_at, freight = int(raw_time), int(raw_freight)
        if shipped_at < 0 or freight < 0:
            raise ValueError(f"{name}:{line}: expected non-negative time and freight")
        key = shipped_at, shipment_id
        if previous is not None and key <= previous:
            raise ValueError(f"{name}:{line}: input does not strictly increase by full key")
        previous = key
        yield shipped_at, shipment_id, freight


def publish_report(paths, output: Path):
    stage = None
    try:
        with ExitStack() as stack:
            inputs = [
                sorted_rows(stack.enter_context(path.open(encoding="utf-8", newline="")), path.name)
                for path in paths
            ]
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", dir=output.parent,
                prefix=f".{output.name}.", suffix=".part", delete=False,
            ) as target:
                stage = Path(target.name)
                writer = csv.writer(target, lineterminator="\n")
                writer.writerow(HEADER)
                previous = None
                count = freight_total = 0
                for row in heapq.merge(*inputs, key=lambda row: row[:2]):
                    key = row[:2]
                    if key == previous:
                        raise ValueError(f"duplicate merge key {key}")
                    writer.writerow(row)
                    previous = key
                    count += 1
                    freight_total += row[2]
        os.replace(stage, output)
        return count, freight_total
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)
