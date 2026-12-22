#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-shipment-receipt.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
test "$(uname -m)" = x86_64
test "$(id -u)" != 0
base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-linux-amd64/17.8.0
name=embedded-postgres-binaries-linux-amd64-17.8.0.jar
curl -fLsS --connect-timeout 12 --max-time 40 "$base/$name" -o "$tmp/$name"
checksum=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810
(cd "$tmp"; printf '%s  %s\n' "$checksum" "$name" | sha256sum -c -; unzip -q "$name" -d package)
set -- "$tmp"/package/*.txz
test "$#" -eq 1
test -f "$1"
mkdir "$tmp/server"
tar -xJf "$1" -C "$tmp/server"
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$tmp/deps" -r "$here/../postgres-shipment-check-not-valid/requirements.txt"
PYTHONPATH="$tmp/deps" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py" "$tmp/server" "$tmp"
