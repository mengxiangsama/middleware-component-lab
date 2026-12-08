#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-payment-notify-bin.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64

if test -n "${LAB_POSTGRES_ROOT:-}"; then
  server=$LAB_POSTGRES_ROOT
else
  name=embedded-postgres-binaries-linux-amd64-17.8.0.jar
  root=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-linux-amd64/17.8.0
  curl -fLsS --connect-timeout 10 --max-time 36 "$root/$name" -o "$tmp/$name"
  digest=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810
  (cd "$tmp"; printf '%s  %s\n' "$digest" "$name" | sha256sum -c -; unzip -q "$name" -d release)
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
PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify.py" "$server"
