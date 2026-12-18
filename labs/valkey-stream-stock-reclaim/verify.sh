#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
unset PYTHONOPTIMIZE PYTHONPATH REDISCLI_AUTH VALKEYCLI_AUTH
tmp=$(mktemp -d "${TMPDIR:-/tmp}/valkey-reserve.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
case "$#" in
  0)
    curl -qfsSL --proto '=https' --connect-timeout 10 --max-time 90 \
        https://codeload.github.com/valkey-io/valkey/tar.gz/refs/tags/8.1.12 \
        -o "$tmp/valkey.tar.gz"
    python3 -B - "$tmp/valkey.tar.gz" <<'PY'
import hashlib
import sys
with open(sys.argv[1], "rb") as package:
    actual = hashlib.file_digest(package, "sha256").hexdigest()
if actual != "675bd143a4c42022f7ce10fb012a7a61e0a70b139ff166e3e63fca2bdf05027b":
    raise SystemExit("Valkey source checksum mismatch")
PY
    tar -xzf "$tmp/valkey.tar.gz" -C "$tmp"
    src="$tmp/valkey-8.1.12"
    GIT_CEILING_DIRECTORIES="$tmp" CLANG_MODULE_CACHE_PATH="$tmp/modules" \
      make -C "$src/src" -j4 MALLOC=libc BUILD_TLS=no OPT=-O2 valkey-server valkey-cli
    set -- "$src/src/valkey-server" "$src/src/valkey-cli"
    ;;
  2) ;;
  *) echo "usage: sh verify.sh [path/to/valkey-server path/to/valkey-cli]" >&2; exit 2 ;;
esac
"$1" --version | grep -F 'v=8.1.12 '
"$2" --version | grep -Fx 'valkey-cli 8.1.12'
python3 -B "$lab/verify.py" "$1" "$2"
python3 -B "$lab/verify_recovery.py" "$1" "$2"
python3 -B "$lab/verify_trim.py" "$1" "$2"
