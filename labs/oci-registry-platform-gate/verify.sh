#!/bin/sh
set -eu
if [ "${LAB_VERIFY_ZSTD:-0}" = 1 ]; then command -v zstd >/dev/null; fi
test "$#" -le 1
platform="$(uname -s):$(uname -m)"
case "$platform" in
    Linux:x86_64)
        name=registry_3.0.0_linux_amd64.tar.gz
        sha=61c9a2c0d5981a78482025b6b69728521fbc78506d68b223d4a2eb825de5ca3d
        url="https://github.com/distribution/distribution/releases/download/v3.0.0/$name"
        ;;
    Darwin:arm64)
        # Distribution v3.0.0 has no macOS release binary. Build the pinned vendored source.
        revision=9ed95e7365224025ee89365e12cf128e1f1bf965
        name=distribution-$revision.tar.gz
        sha=b95de0ad270f6582ed2ce26eeeb6ddb227ce8a432a6aec99d9310fc6430f38d7
        url="https://codeload.github.com/distribution/distribution/tar.gz/$revision"
        ;;
    *) echo "Supported hosts: Linux x86_64 or macOS arm64" >&2; exit 2 ;;
esac
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/oci-platform.XXXXXXXX")
tmp=$(CDPATH= cd -- "$tmp" && pwd)
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
archive=${1:-"$tmp/$name"}
if [ "$#" -eq 0 ]; then
    curl -q -fLsS --connect-timeout 8 --max-time 90 "$url" -o "$archive"
fi
if [ "$platform" = Darwin:arm64 ]; then
    printf '%s  %s\n' "$sha" "$archive" | shasum -a 256 -c - >/dev/null
    tar -xzf "$archive" -C "$tmp"
    (
        cd "$tmp/distribution-$revision"
        export HOME="$tmp" GOCACHE="$tmp/go-build" GOPATH="$tmp/gopath" GOTMPDIR="$tmp"
        export GOTOOLCHAIN=local GOPROXY=off GOWORK=off GOENV=off CGO_ENABLED=0
        unset GOOS GOARCH GOFLAGS
        pkg=github.com/distribution/distribution/v3/version
        go build -trimpath -buildvcs=false -mod=vendor \
            -ldflags "-X $pkg.version=v3.0.0 -X $pkg.revision=$revision" \
            -o "$tmp/registry" ./cmd/registry
    )
else
    printf '%s  %s\n' "$sha" "$archive" | sha256sum -c - >/dev/null
    tar -xzf "$archive" -C "$tmp" registry
fi
(cd "$tmp" && ./registry --version)
TMPDIR="$tmp" python3 -B "$here/verify.py" "$tmp/registry"
