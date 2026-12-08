#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case ${1:-} in
    ""|--jdbc) test "$#" -le 1 ;;
    *) echo "usage: sh verify.sh [--jdbc]" >&2; exit 2 ;;
esac
test "$(id -u)" -ne 0
test "$(uname -m)" = x86_64
test "$(uname -s)" = Linux
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mysql-commission-pkg.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

if test -n "${LAB_MYSQL_ROOT:-}" && test -n "${LAB_LIBAIO_DIR:-}"; then
    server=$LAB_MYSQL_ROOT
    aio=$LAB_LIBAIO_DIR
else
    name=mysql-community-server-core_8.0.46-1debian12_amd64.deb
    curl -fLsS --connect-timeout 8 --max-time 65 \
        "https://repo.mysql.com/apt/debian/pool/mysql-8.0/m/mysql-community/$name" -o "$tmp/$name"
    curl -fLsS --connect-timeout 8 --max-time 25 \
        https://deb.debian.org/debian/pool/main/liba/libaio/libaio1_0.3.113-4_amd64.deb -o "$tmp/libaio.deb"
    (
        cd "$tmp"
        printf '%s  %s\n' 044382821e4e9d00e20f946d252cfadae593f69f0e10e1ad25a453963fb728a9 "$name" \
            d1476e4beab3d85f8a7d31de94c27472711ed3ef399ce70708e24b259426125b libaio.deb | sha256sum -c -
        dpkg-deb -x "$name" server
        dpkg-deb -x libaio.deb aio
    )
    server=$tmp/server
    aio=$tmp/aio/usr/lib/x86_64-linux-gnu
fi
if test -n "${LAB_PYMYSQL_DIR:-}"; then
    driver=$LAB_PYMYSQL_DIR
else
    driver=$tmp/driver
    python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
        --retries 1 --timeout 12 --target "$driver" -r "$here/requirements.txt"
fi
test -x "$server/usr/sbin/mysqld"
test -d "$aio"
if test "${1:-}" = --jdbc; then
    name=mysql-connector-j-8.4.0.jar
    if test -n "${LAB_CONNECTOR_J_JAR:-}"; then
        jar=$LAB_CONNECTOR_J_JAR
    else
        jar=$tmp/$name
        curl -fLsS --connect-timeout 8 --max-time 30 \
            "https://repo.maven.apache.org/maven2/com/mysql/mysql-connector-j/8.4.0/$name" -o "$jar"
    fi
    printf '%s  %s\n' d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5 "$jar" | sha256sum -c -
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify_jdbc.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio" "$jar"
else
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$here/verify.py" "$server/usr/sbin/mysqld" "$server/usr" "$aio"
fi
