#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case "${1:-}" in
    redis)
        version=7.4.12
        url=https://download.redis.io/releases/redis-7.4.12.tar.gz
        digest=56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924
        optimize=OPTIMIZATION=-O1
        baseline="$lab/../redis-award-cutoff-ties/verify.py"
        ;;
    valkey)
        version=8.1.12
        url=https://codeload.github.com/valkey-io/valkey/tar.gz/refs/tags/8.1.12
        digest=675bd143a4c42022f7ce10fb012a7a61e0a70b139ff166e3e63fca2bdf05027b
        optimize=OPT=-O2
        baseline="$lab/verify.py"
        ;;
    *) echo "usage: sh verify.sh redis|valkey [server-binary cli-binary]" >&2; exit 2 ;;
esac
engine=$1
shift
unset REDISCLI_AUTH VALKEYCLI_AUTH PYTHONPATH PYTHONOPTIMIZE MAKEFLAGS
tmp=$(mktemp -d "${TMPDIR:-/tmp}/award-cutoff.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
case "$#" in
    0)
        curl -qfsSL --proto '=https' --proto-redir '=https' --connect-timeout 8 --max-time 90 \
            --retry 1 --retry-max-time 30 "$url" -o "$tmp/source.tgz"
        python3 -B - "$tmp/source.tgz" "$digest" <<'PY'
import hashlib
import sys
with open(sys.argv[1], "rb") as archive:
    if hashlib.sha256(archive.read()).hexdigest() != sys.argv[2]:
        raise SystemExit("source checksum mismatch")
PY
        tar -xzf "$tmp/source.tgz" -C "$tmp"
        src="$tmp/$engine-$version"
        export GIT_CEILING_DIRECTORIES="$tmp" CLANG_MODULE_CACHE_PATH="$tmp/modules"
        # Do not race the two top-level submakes while bootstrapping dependencies.
        for tool in server cli; do
            make -s -C "$src" -j4 MALLOC=libc BUILD_TLS=no "$optimize" "$engine-$tool"
        done
        set -- "$src/src/$engine-server" "$src/src/$engine-cli"
        ;;
    2) ;;
    *) echo "supply both local binaries or neither" >&2; exit 2 ;;
esac
"$1" --version | grep -F "v=$version "
"$2" --version | grep -Fx "$engine-cli $version"
python3 -B "$baseline" "$1" "$2"
python3 -B "$lab/verify_award.py" "$1" "$2"
python3 -B "$lab/verify_settlement.py" "$1" "$2"
