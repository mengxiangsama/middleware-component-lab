import csv
import hashlib
import io
import json
from pathlib import Path
import sys

report = Path("report.csv")
manifest = Path("report.manifest.json")
sequence = Path("sequence")
generation = int(sequence.read_text()) + 1 if sequence.exists() else 1
sequence.write_text(str(generation))
with Path("input.csv").open(newline="") as f:
    rows = list(csv.DictReader(f))
payload = io.StringIO(newline="")
writer = csv.writer(payload, lineterminator="\n")
writer.writerow(["generation", "tracking", "units"])
for row in rows:
    writer.writerow([generation, row["tracking"], int(row["units"])])
body = payload.getvalue().encode("utf-8")
if sys.argv[1] in ("both", report.name):
    report.write_bytes(body)
if sys.argv[1] in ("both", manifest.name):
    meta = {"generation": generation, "rows": len(rows),
            "units": sum(int(row["units"]) for row in rows),
            "sha256": hashlib.sha256(body).hexdigest()}
    manifest.write_text(json.dumps(meta) + "\n", encoding="utf-8")
