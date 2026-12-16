#!/bin/sh
set -eu
test "$(uname -s)/$(uname -m)" = Darwin/arm64 || { echo "requires macOS arm64" >&2; exit 2; }
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mcl-batch-tools.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
unset PYTHONOPTIMIZE
case "$#:${1:-}" in
    0:) mode=latest ;;
    1:--shifts) mode=verify_shifts.py ;;
    1:--handover) mode=verify_handover.py ;;
    *) echo "usage: $0 [--shifts|--handover]" >&2; exit 2 ;;
esac

download_release() {
    project=$1
    version=$2
    digest=$3
    name=$project-$version.darwin-arm64
    archive=$name.tar.gz
    curl -qfsSL --proto '=https' --retry 1 --connect-timeout 10 --max-time 180 \
        "https://github.com/prometheus/$project/releases/download/v$version/$archive" -o "$tmp/$archive"
    (cd "$tmp" && printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 -c -)
    shift 3
    tar -xzf "$tmp/$archive" -C "$tmp" --strip-components 1 "$@"
}

bin=${LAB_PROM_BIN_DIR:-$tmp}
if test -z "${LAB_PROM_BIN_DIR:-}"; then
    download_release pushgateway 1.11.4 ea2f59f76ba498268efb0b8d6fb0aa0bf428ee74e24301531b30e9eed5222041 \
        pushgateway-1.11.4.darwin-arm64/pushgateway
    download_release prometheus 3.16.0 f7c71b553316f822bdd860a3ea527ebefb2f8e944e5b7dfd419ae2653cf3ba01 \
        prometheus-3.16.0.darwin-arm64/prometheus prometheus-3.16.0.darwin-arm64/promtool
fi

if test "$mode" != latest; then
    test "$(id -u)" -ne 0
    "$bin/promtool" check config "$lab/prometheus-shifts.yml"
    here=$lab/../mysql-commission-settlement
    . "$here/mysql-macos-env.sh"
    PYTHONNOUSERSITE=1 PYTHONPATH="$driver" python3 -B "$lab/$mode" \
        "$binary" "$base" "$aio" "$bin/pushgateway" "$bin/prometheus"
else
    "$bin/promtool" check config "$lab/prometheus.yml"
    python3 -B "$lab/verify.py" "$bin/pushgateway"
    python3 -B "$lab/verify_freshness.py" "$bin/pushgateway" "$bin/prometheus"
fi
