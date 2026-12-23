#!/bin/sh
set -eu
test "$(id -u)" != 0
python3 -c 'import sys; sys.exit(0 if __debug__ else "Tests require Python assertions")'
case "$(uname -s):$(uname -m)" in
    Darwin:arm64)
        platform=darwin-arm64v8
        version=17.12.0
        checksum=31fcf0b329fa909e050c1bc615bdb0fd6180add1043c2612f5acd5a086449c0b
        ;;
    Linux:x86_64)
        platform=linux-amd64
        version=17.8.0
        checksum=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810
        ;;
    *) echo 'Requires macOS arm64 or Linux x86_64' >&2; exit 2 ;;
esac
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-shipment-batch.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
artifact=embedded-postgres-binaries-$platform
base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/$artifact/$version
name=$artifact-$version.jar
if [ -n "${PG_LAB_JAR:-}" ]; then
    cp -- "$PG_LAB_JAR" "$tmp/$name"
else
    curl -q -fLsS --proto '=https' --connect-timeout 12 --max-time 60 "$base/$name" -o "$tmp/$name"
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
PYTHONPATH="$tmp/deps" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py" "$tmp/server" "$tmp"
