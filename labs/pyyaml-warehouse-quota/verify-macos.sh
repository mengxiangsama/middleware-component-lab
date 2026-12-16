#!/bin/sh
set -eu
test "$(uname -s):$(uname -m)" = Darwin:arm64 || exit 2
test "$#" -eq 0 || exit 2
unset PYTHONOPTIMIZE
umask 077
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/etcd-quota.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
curl -q -fsSL --proto '=https' --max-time 90 \
  https://github.com/etcd-io/etcd/releases/download/v3.6.8/etcd-v3.6.8-darwin-arm64.zip \
  -o "$work/etcd.zip"
(cd "$work" && printf '%s  %s\n' \
  fa4e24e95c813d63123b19e939fa007251d16a9147bb20dee7cfafe770fc04a8 etcd.zip | shasum -a 256 -c -)
for tool in etcd etcdctl etcdutl; do
  unzip -p "$work/etcd.zip" "etcd-v3.6.8-darwin-arm64/$tool" > "$work/$tool"
  chmod 700 "$work/$tool"
done
python3 -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: \
  --target "$work/deps" -r "$lab/requirements.txt"
export ETCD_BIN="$work/etcd" PYTHONPATH="$work/deps" PYTHONNOUSERSITE=1
export TMPDIR="$work"
for entry in verify_etcd verify_publishers verify_receipts verify_retention verify_recovery; do
  python3 -B "$lab/$entry.py"
done
