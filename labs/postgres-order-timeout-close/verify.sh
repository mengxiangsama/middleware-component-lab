#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-order-close-bin.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
test "$(id -u)" -ne 0
test "$#" -le 1 || exit 2
mode=${1:-}
case "$mode" in ""|--paging|--multi|--deadlock|--receipt) ;; *) echo 'Usage: verify.sh [--paging|--multi|--deadlock|--receipt]' >&2; exit 2 ;; esac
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

if test -n "${LAB_POSTGRES_ROOT:-}"; then
  server=$LAB_POSTGRES_ROOT
else
  artifact=embedded-postgres-binaries-$platform
  name=$artifact-17.8.0.jar
  root=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/$artifact/17.8.0
  curl -qfLsS --connect-timeout 10 --max-time 120 "$root/$name" -o "$tmp/$name"
  python3 - "$tmp/$name" "$checksum" <<'PYDIGEST'
import hashlib
from pathlib import Path
import sys

if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != sys.argv[2]:
    raise SystemExit("PostgreSQL package checksum mismatch")
PYDIGEST
  unzip -q "$tmp/$name" -d "$tmp/release"
  set -- "$tmp"/release/*.txz
  test "$#" -eq 1
  test -f "$1"
  server=$tmp/server
  mkdir "$server"
  tar -xJf "$1" -C "$server"
fi
test -x "$server/bin/postgres"

if test -n "${LAB_PSYCOPG_DIR:-}"; then
  driver=$LAB_PSYCOPG_DIR
else
  driver=$tmp/driver
  python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir \
    --retries 1 --timeout 15 --target "$driver" -r "$here/requirements.txt"
fi
set -- "$server"
if test -n "$mode"; then set -- "$@" "$mode"; fi
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify.py" "$@"
