# Source with tmp set to this lab's private temporary directory.
if test -n "${LAB_NATS_SERVER:-}"; then
    nats_server=$LAB_NATS_SERVER
elif test "$(uname -s):$(uname -m)" = Darwin:arm64; then
    pkg=nats-server-v2.15.3-darwin-arm64
    curl -fLsS --connect-timeout 8 --max-time 65 \
        "https://github.com/nats-io/nats-server/releases/download/v2.15.3/$pkg.tar.gz" -o "$tmp/$pkg.tar.gz"
    (
        cd "$tmp"
        printf '%s  %s\n' a7e25e32247024449e32dcb7129ff416dca3a2cd569fe3c205603ecf8fe5f810 "$pkg.tar.gz" | shasum -a 256 -c -
        tar -xzf "$pkg.tar.gz" "$pkg/nats-server"
    )
    nats_server=$tmp/$pkg/nats-server
else
    asset=nats-server-v2.15.3-linux-amd64.tar.gz
    curl -fLsS --connect-timeout 8 --max-time 65 \
      "https://github.com/nats-io/nats-server/releases/download/v2.15.3/$asset" -o "$tmp/$asset"
    (
        cd "$tmp"
        printf '%s  %s\n' 32e18c1e78d7ef4f86e483070eef3abb2647c3d4d67e29668077c7ad81da0797 "$asset" | sha256sum -c -
        tar -xzf "$asset"
    )
    nats_server=$tmp/nats-server-v2.15.3-linux-amd64/nats-server
fi
if test -n "${LAB_NATSPY_DIR:-}"; then
    nats_driver=$LAB_NATSPY_DIR
else
    nats_driver=$tmp/nats-driver
    python3 -m pip --disable-pip-version-check install --no-cache-dir --only-binary=:all: \
        --retries 1 --timeout 12 --target "$nats_driver" nats-py==2.13.0
fi
test -x "$nats_server"
