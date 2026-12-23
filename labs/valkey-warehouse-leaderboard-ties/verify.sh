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
    *) echo "usage: sh verify.sh redis|valkey [--wallet (redis only)] [server-binary cli-binary]" >&2; exit 2 ;;
esac
engine=$1
shift
wallet=no
if [ "${1:-}" = --wallet ]; then
    test "$engine" = redis || { echo "wallet example requires redis" >&2; exit 2; }
    test "$(id -u)" != 0
    umask 077
    wallet=yes
    shift
fi
unset REDISCLI_AUTH VALKEYCLI_AUTH PYTHONPATH PYTHONOPTIMIZE MAKEFLAGS
tmp=$(mktemp -d "${TMPDIR:-/tmp}/award-cutoff.XXXXXXXX")
cleanup() {
    if [ -e "$tmp/data/postmaster.pid" ]; then
        echo "PostgreSQL shutdown unconfirmed, keeping test directory" >&2
        return
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
export TMPDIR="$tmp" PYTHONNOUSERSITE=1
check_archive() {
    python3 -B - "$1" "$2" <<'PY'
import hashlib
import sys
with open(sys.argv[1], "rb") as archive:
    if hashlib.sha256(archive.read()).hexdigest() != sys.argv[2]:
        raise SystemExit("source checksum mismatch")
PY
}
case "$#" in
    0)
        curl -qfsSL --proto '=https' --proto-redir '=https' --connect-timeout 8 --max-time 90 \
            --retry 1 --retry-max-time 30 "$url" -o "$tmp/source.tgz"
        check_archive "$tmp/source.tgz" "$digest"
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
if [ "$engine" = valkey ]; then
    python3 -B "$lab/verify_tiers.py" "$1" "$2"
fi
python3 -B "$lab/verify_award.py" "$1" "$2"
python3 -B "$lab/verify_settlement.py" "$1" "$2"
python3 -B "$lab/verify_history.py" "$1" "$2"

if [ "$engine" = redis ]; then
    python3 -B "$lab/../redis-award-eligibility-intersection/verify.py" "$1" "$2"
    python3 -B "$lab/verify_filtered.py" "$1" "$2"
    python3 -B "$lab/verify_arrival.py" "$1" "$2"
fi

[ "$wallet" = yes ] || exit 0
server=$1
cli=$2
if [ -n "${LAB_AWARD_PG:-}" ] && [ -n "${LAB_AWARD_DRIVER:-}" ]; then
    pg=$LAB_AWARD_PG
    driver=$LAB_AWARD_DRIVER
else
    case "$(uname -s)-$(uname -m)" in
        Darwin-arm64)
            target=darwin-arm64v8
            checksum=19022eadefcbb09274519e88daa3cf3f5888d5fdd96beaf63922285970e6adc3 ;;
        Linux-x86_64)
            target=linux-amd64
            checksum=5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810 ;;
        *) echo 'requires macOS arm64 or Linux x86_64' >&2; exit 2 ;;
    esac
    artifact=embedded-postgres-binaries-$target
    base=https://repo.maven.apache.org/maven2/io/zonky/test/postgres/$artifact/17.8.0
    jar="$tmp/$artifact-17.8.0.jar"
    curl -qfsSL --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 90 \
        "$base/$artifact-17.8.0.jar" -o "$jar"
    check_archive "$jar" "$checksum"
    unzip -q "$jar" -d "$tmp/package"
    set -- "$tmp"/package/*.txz
    test "$#" -eq 1
    pg="$tmp/pg"
    mkdir "$pg"
    tar -xJf "$1" -C "$pg"
    driver="$tmp/deps"
    python3 -m pip --disable-pip-version-check install --only-binary=:all: --no-cache-dir \
        --retries 1 --timeout 15 --target "$driver" -r "$lab/../postgres-shipment-check-not-valid/requirements.txt"
fi
env -i PATH="$PATH" HOME="$tmp" TMPDIR="$tmp" LC_ALL=C PYTHONPATH="$driver" PYTHONNOUSERSITE=1 \
    python3 -B "$lab/verify_wallet.py" "$pg" "$tmp" "$server" "$cli"
