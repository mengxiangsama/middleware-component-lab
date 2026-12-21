#!/usr/bin/env bash
set -euo pipefail
case "${1:-}" in ""|--mysql-lifecycle) test "$#" -le 1 ;; *) exit 2 ;; esac

lab_dir=$(cd "$(dirname "$0")" && pwd)
build_dir=$(mktemp -d "${TMPDIR:-/tmp}/memcached-coupon-build.XXXXXX")

cleanup() {
    local status=$?
    if [[ $status -ne 0 && -f "$build_dir/build.log" ]]; then
        tail -n 50 "$build_dir/build.log" >&2
    fi
    rm -r -- "$build_dir"
}
trap cleanup EXIT
cd "$build_dir"

curl -fsSL --proto "=https" --proto-redir "=https" --connect-timeout 15 --max-time 75 -o memcached-1.6.46.tar.gz https://www.memcached.org/files/memcached-1.6.46.tar.gz
curl -fsSL --proto "=https" --proto-redir "=https" --connect-timeout 15 --max-time 75 -o libevent-2.1.13-stable.tar.gz https://github.com/libevent/libevent/releases/download/release-2.1.13-stable/libevent-2.1.13-stable.tar.gz
curl -fsSL --proto "=https" --proto-redir "=https" --connect-timeout 15 --max-time 75 -o pkgconf-3.0.11.tar.xz https://github.com/pkgconf/pkgconf/releases/download/pkgconf-3.0.11/pkgconf-3.0.11.tar.xz
python3 - <<'PYTHON'
from hashlib import sha256
from pathlib import Path

expected = {
    "memcached-1.6.46.tar.gz": "a2a91689bfef6b773d7c7d4ddeaf9ceaf6b765e496fe62126db04c5251d0c33e",
    "libevent-2.1.13-stable.tar.gz": "f7e9383b8c0baa81b687e5b5eecc01beefaf1b19b64151d95ed61647fe7a315c",
    "pkgconf-3.0.11.tar.xz": "d0cd841bc8e55b9da888106c00dc256d05b7d1d8e5a46f4be4eb4c5125bd2dc4",
}
for archive, digest in expected.items():
    if sha256(Path(archive).read_bytes()).hexdigest() != digest:
        raise SystemExit(f"checksum mismatch: {archive}")
    print(f"{archive}: OK")
PYTHON
tar -xzf memcached-1.6.46.tar.gz
tar -xzf libevent-2.1.13-stable.tar.gz
tar -xf pkgconf-3.0.11.tar.xz

echo "Building pkgconf 3.0.11, libevent 2.1.13 and Memcached 1.6.46"
(
    cd pkgconf-3.0.11
    ./configure --disable-shared --enable-static
    make -j4
    cd "$build_dir/libevent-2.1.13-stable"
    ./configure --disable-openssl --disable-shared --enable-static --prefix="$build_dir/libevent-local"
    make -j4
    make install
    cd "$build_dir/memcached-1.6.46"
    PKG_CONFIG="$build_dir/pkgconf-3.0.11/pkgconf" ./configure --with-libevent="$build_dir/libevent-local"
    make -j4
) > build.log 2>&1
rm build.log

python3 -B -u "$lab_dir/verify.py" --binary "$build_dir/memcached-1.6.46/memcached"

if [[ ${1:-} == --mysql-lifecycle ]]; then
    MEMCACHED_LAB_BIN="$build_dir/memcached-1.6.46/memcached" \
        sh "$lab_dir/../mysql-coupon-claim-quota/verify.sh" --cached-lifecycle
fi
