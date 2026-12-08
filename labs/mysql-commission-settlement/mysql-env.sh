# Shared by the isolated MySQL verifiers. Source with here and tmp already set.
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
