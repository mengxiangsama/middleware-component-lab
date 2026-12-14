# macOS arm64 only. Source with here and tmp set to the shared lab and private workspace.
if test -n "${LAB_MYSQL_MAC_ROOT:-}"; then
    base=$LAB_MYSQL_MAC_ROOT
else
    base=$tmp/mysql
    mkdir "$base"
    curl -fLsS --connect-timeout 10 --max-time 180 \
        https://cdn.mysql.com/Downloads/MySQL-8.0/mysql-8.0.46-macos15-arm64.tar.gz \
        -o "$tmp/mysql.tar.gz"
    (cd "$tmp" && printf '%s  %s\n' \
        6ca4a361a45f5019fbf6d500997986b4aaf6f0e30ff9c41179d1e8ecd635f3db mysql.tar.gz | shasum -a 256 -c -)
    tar -xzf "$tmp/mysql.tar.gz" --strip-components 1 -C "$base"
fi
binary=$base/bin/mysqld
test -x "$binary"
aio=$base/lib
driver=${LAB_PYMYSQL_DIR:-$tmp/driver}
if test -z "${LAB_PYMYSQL_DIR:-}"; then
    python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
        --retries 1 --timeout 12 --target "$driver" -r "$here/requirements.txt"
fi
