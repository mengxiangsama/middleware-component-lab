#!/bin/sh
set -eu
case "${1:-}" in
    "") test "$#" -eq 0; entry=check.py ;;
    --validity) test "$#" -eq 1; entry=verify_validity.py ;;
    --lifecycle) test "$#" -eq 1; entry=verify_lifecycle.py ;;
    --cached-lifecycle) test "$#" -eq 1; entry=verify_cached_lifecycle.py ;;
    --tail) test "$#" -eq 1; entry=verify_tail.py ;;
    --events) test "$#" -eq 1; entry=verify_events.py ;;
    --consent) test "$#" -eq 1; entry=verify_consent.py ;;
    --audience) test "$#" -eq 1; entry=verify_audience.py ;;
    *) exit 2 ;;
esac
test "$(id -u)" -ne 0
python3 -c 'import sys; sys.exit(0 if __debug__ else "Tests require Python assertions")'
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
here=$lab/../mysql-commission-settlement
tmp=$(mktemp -d "${TMPDIR:-/tmp}/coupon-claim.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
case "$(uname -s):$(uname -m)" in
    Linux:x86_64)
        . "$here/mysql-env.sh"
        binary=$server/usr/sbin/mysqld
        base=$server/usr
        ;;
    Darwin:arm64) . "$here/mysql-macos-env.sh" ;;
    *) echo "Requires Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
if test "$entry" = verify_audience.py || test "$entry" = verify_consent.py ||
   test "$entry" = verify_events.py || test "$entry" = verify_tail.py; then
    dep=RoaringBitmap-1.6.29.jar
    if test -n "${LAB_ROARING_JAR:-}"; then
        cp "$LAB_ROARING_JAR" "$tmp/$dep"
    else
        curl -qfsSL --retry 1 --connect-timeout 8 --max-time 60 \
            "https://repo.maven.apache.org/maven2/org/roaringbitmap/RoaringBitmap/1.6.29/$dep" -o "$tmp/$dep"
    fi
    python3 - "$tmp/$dep" <<'PY'
import hashlib
from pathlib import Path
import sys

if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != "db39cb8c71709e22d6746fc6c7588f6531a7ead0e253f671d4942f8857a56eb3":
    raise SystemExit("unexpected RoaringBitmap package")
PY
    mkdir "$tmp/classes"
    javac --release 17 -encoding UTF-8 -cp "$tmp/$dep" -d "$tmp/classes" \
        "$lab/../roaring-bitmap-coupon-audience/src/main/java/io/github/middlewarelab/roaringaudience/ReturnAudience.java"
    export AUDIENCE_CP="$tmp/classes:$tmp/$dep"
fi
TMPDIR="$tmp" PYTHONNOUSERSITE=1 PYTHONPATH="$driver:$here" python3 -B "$lab/$entry" \
    "$binary" "$base" "$aio"
