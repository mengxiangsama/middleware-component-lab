#!/bin/sh
set -eu
umask 077
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
test "$(id -u)" != 0
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64)
        target=linux-amd64
        checksum=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810 ;;
    Darwin-arm64)
        target=darwin-arm64v8
        checksum=19022eadefcbb09274519e88daa3cf3f5888d5fdd96beaf63922285970e6adc3 ;;
    *) echo "requires Linux x86_64 or macOS arm64" >&2; exit 1 ;;
esac
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-shipment-lease.XXXXXX")
cleanup() {
    if test -e "$tmp/data/postmaster.pid"; then
        echo "PostgreSQL shutdown unconfirmed, keeping private test directory" >&2
        return
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
artifact=embedded-postgres-binaries-$target
base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/$artifact/17.8.0
name=$artifact-17.8.0.jar
curl -q -fLsS --proto '=https' --connect-timeout 12 --max-time 90 "$base/$name" -o "$tmp/$name"
python3 -B - "$tmp/$name" "$checksum" <<'PY'
import hashlib
from pathlib import Path
import sys
if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != sys.argv[2]:
    raise SystemExit("PostgreSQL archive checksum mismatch")
PY
unzip -q "$tmp/$name" -d "$tmp/package"
set -- "$tmp"/package/*.txz
test "$#" -eq 1
test -f "$1"
mkdir "$tmp/server"
tar -xJf "$1" -C "$tmp/server"
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$tmp/deps" -r "$here/../postgres-shipment-check-not-valid/requirements.txt"
# libpq also accepts PGHOSTADDR and PGSERVICE. Do not inherit ambient connection settings.
env -i PATH="$PATH" HOME="$tmp" LC_ALL=C PYTHONPATH="$tmp/deps" PYTHONNOUSERSITE=1 \
    python3 -B "$here/verify.py" "$tmp/server" "$tmp"
