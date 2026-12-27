#!/bin/sh
set -eu
test "$(id -u)" != 0
if [ "$#" -gt 0 ]; then
    if [ "$#" -ne 1 ] || { [ "$1" != "--local-time" ] && [ "$1" != "--rule-change" ]; }; then
        echo 'Usage: verify.sh [--local-time|--rule-change]' >&2
        exit 2
    fi
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Local time checks require Python 3.11+")'
    PYTHONNOUSERSITE=1 python3 -c 'from zoneinfo import ZoneInfo; ZoneInfo("America/Los_Angeles"); ZoneInfo("America/Phoenix")'
fi
mode=${1:-}
python3 -c 'import sys; sys.exit(0 if __debug__ else "Tests require Python assertions")'
case "$(uname -s):$(uname -m)" in
    Darwin:arm64)
        platform=darwin-arm64v8
        checksum=19022eadefcbb09274519e88daa3cf3f5888d5fdd96beaf63922285970e6adc3
        ;;
    Linux:x86_64)
        platform=linux-amd64
        checksum=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810
        ;;
    *) echo 'Requires macOS arm64 or Linux x86_64' >&2; exit 2 ;;
esac
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-dock-slot.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
artifact=embedded-postgres-binaries-$platform
base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/$artifact/17.8.0
name=$artifact-17.8.0.jar
if [ -n "${DOCK_POSTGRES_JAR:-}" ]; then
    cp -- "$DOCK_POSTGRES_JAR" "$tmp/$name"
else
    curl -qfLsS --connect-timeout 12 --max-time 180 "$base/$name" -o "$tmp/$name"
fi
python3 - "$tmp/$name" "$checksum" <<'PY'
import hashlib
from pathlib import Path
import sys

if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != sys.argv[2]:
    raise SystemExit("PostgreSQL package checksum mismatch")
PY
unzip -q "$tmp/$name" -d "$tmp/package"
set -- "$tmp"/package/*.txz
test "$#" -eq 1
test -f "$1"
mkdir "$tmp/server"
tar -xJf "$1" -C "$tmp/server"
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$tmp/deps" -r "$here/../postgres-shipment-check-not-valid/requirements.txt"
if [ "$mode" = "--rule-change" ]; then
    for version in 2024.2 2025.1; do
        python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir \
            --retries 1 --timeout 15 --target "$tmp/$version" "tzdata==$version"
    done
fi
if [ -n "$mode" ]; then
    PYTHONPATH="$tmp/deps:$here/../zoneinfo-dock-local-time" PYTHONNOUSERSITE=1 \
        python3 -B "$here/verify.py" "$tmp/server" "$tmp" "$mode"
else
    PYTHONPATH="$tmp/deps" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py" "$tmp/server" "$tmp"
fi
