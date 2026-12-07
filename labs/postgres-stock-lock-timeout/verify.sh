#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/postgres-stock-timeout.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
test "$(uname -m)" = x86_64
test "$(id -u)" != 0
base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/embedded-postgres-binaries-linux-amd64/17.8.0
name=embedded-postgres-binaries-linux-amd64-17.8.0.jar
curl -fLsS --connect-timeout 12 --max-time 40 "$base/$name" -o "$tmp/$name"
curl -fLsS --max-time 20 "$base/$name.sha1" -o "$tmp/checksum"
checksum=$(cat "$tmp/checksum")
(cd "$tmp"; printf '%s  %s\n' "$checksum" "$name" | sha1sum -c -; unzip -q "$name" -d package)
set -- "$tmp"/package/*.txz
test "$#" -eq 1
test -f "$1"
mkdir "$tmp/server"
tar -xJf "$1" -C "$tmp/server"
test -x "$tmp/server/bin/postgres"
python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir --retries 1 --timeout 15 --target "$tmp/deps" -r "$here/requirements.txt"
PYTHONPATH="$tmp/deps" PYTHONNOUSERSITE=1 python3 -B "$here/verify.py" "$tmp/server" "$tmp"
