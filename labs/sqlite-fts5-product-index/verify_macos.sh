#!/bin/sh
# Optional macOS test runner for dynamically linked Python. No system installation.
set -eu
test "$(uname -s)" = Darwin || { echo "Requires macOS" >&2; exit 2; }
xcode-select -p >/dev/null 2>&1 || { echo "Requires an installed C compiler" >&2; exit 2; }
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/sqlite-title-build.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
curl -qfsSL --proto '=https' --connect-timeout 8 --max-time 60 \
    https://www.sqlite.org/2026/sqlite-amalgamation-3510300.zip -o "$tmp/source.zip"
python3 -B - "$tmp" <<'PY'
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile

root = Path(sys.argv[1])
with ZipFile(root / "source.zip") as archive:
    source = archive.read("sqlite-amalgamation-3510300/sqlite3.c")
# https://www.sqlite.org/releaselog/3_51_3.html
digest = "32d5424f97e0a7fc5ed2f6335afbb58be4e0298bd7117a34e39d345ff13d859e"
if hashlib.sha3_256(source).hexdigest() != digest:
    raise SystemExit("unexpected sqlite3.c digest")
(root / "sqlite3.c").write_bytes(source)
print("sqlite3.c SHA3-256 OK")
PY
TMPDIR="$tmp" cc -dynamiclib -O1 -DSQLITE_THREADSAFE=1 -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_COLUMN_METADATA \
    "$tmp/sqlite3.c" -o "$tmp/libsqlite3.dylib"
ln -s libsqlite3.dylib "$tmp/libsqlite3.0.dylib"
# Only this Python invocation sees the temporary library. Verify the runtime before testing.
DYLD_LIBRARY_PATH="$tmp" python3 -B - "$lab" <<'PY'
import runpy
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

with closing(sqlite3.connect(":memory:")) as db:
    source, fts = db.execute("SELECT sqlite_source_id(),sqlite_compileoption_used('ENABLE_FTS5')").fetchone()
    if not fts or not source.endswith("737ae4a34738ffa0c3ff7f9bb18df914dd1cad163f28fd6b6e114a344fe6d618"):
        raise SystemExit("Python did not load the pinned SQLite 3.51.3 with FTS5")
sys.path.insert(0, sys.argv[1])
if not __debug__:
    raise SystemExit("run without optimization to enable assertions")
for case in ("verify_versions", "verify_suppliers", "verify_cutover", "verify_export", "verify_literal_export"):
    runpy.run_path(str(Path(sys.argv[1]) / (case + ".py")), run_name="__main__")
PY
