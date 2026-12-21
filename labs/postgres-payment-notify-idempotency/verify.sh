#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-payment-notify-bin.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
test "$(id -u)" -ne 0
test "$#" -le 1 || exit 2
mode=${1:-}
case "$mode" in ""|--trade) ;; *) echo 'Usage: verify.sh [--trade]' >&2; exit 2 ;; esac
python3 -c 'import sys; sys.exit(0 if __debug__ else "Verification requires Python assertions")'
case "$(uname -s):$(uname -m)" in
  Darwin:arm64)
    platform=darwin-arm64v8
    digest=19022eadefcbb09274519e88daa3cf3f5888d5fdd96beaf63922285970e6adc3 ;;
  Linux:x86_64)
    platform=linux-amd64
    digest=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810 ;;
  *) echo 'Requires macOS arm64 or Linux x86_64' >&2; exit 2 ;;
esac

if test -n "${LAB_POSTGRES_ROOT:-}"; then
  server=$LAB_POSTGRES_ROOT
else
  artifact=embedded-postgres-binaries-$platform
  name=$artifact-17.8.0.jar
  root=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/$artifact/17.8.0
  curl -qfLsS --connect-timeout 10 --max-time 90 "$root/$name" -o "$tmp/$name"
  (cd "$tmp"
   if command -v sha256sum >/dev/null; then
     printf '%s  %s\n' "$digest" "$name" | sha256sum -c -
   else
     printf '%s  %s\n' "$digest" "$name" | shasum -a 256 -c -
   fi
   unzip -q "$name" -d release)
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
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify.py" "$server" "$mode"
