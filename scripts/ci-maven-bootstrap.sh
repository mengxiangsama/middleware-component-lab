#!/bin/sh
# Start only the pinned Maven in CI. Maven goals run in a separate step.
set -eu
fail() { printf 'Maven bootstrap: %s\n' "$*" >&2; exit 1; }
[ "$#" -eq 2 ] || fail "usage: $0 WRAPPER_PROPERTIES ABSOLUTE_RUNNER_TEMP"
properties=$1
parent=$2
case "$parent" in /*) ;; *) fail "runner temp must be absolute" ;; esac
[ -d "$parent" ] || fail "runner temp does not exist"
[ -r "$properties" ] || fail "missing Wrapper properties"
url=$(sed -n 's/^distributionUrl=//p' "$properties")
sha=$(sed -n 's/^distributionSha256Sum=//p' "$properties")
printf '%s' "$sha" | grep -Eq '^[0-9a-f]{64}$' && [ "${#sha}" -eq 64 ] ||
    fail "expected one pinned SHA-256 in Wrapper properties"
# Plain HTTP is allowed only for the loopback integration fixture.
case "$url" in
    https://* | http://127.0.0.1:*/*) ;;
    *) fail "expected HTTPS distribution URL" ;;
esac
name=${url##*/}
printf '%s' "$name" | grep -Eq '^apache-maven-[0-9]+(\.[0-9]+){2}-bin\.zip$' ||
    fail "expected a pinned Apache Maven release ZIP"
if printf '%s' "$url" | grep -q '[[:space:]]'; then fail "invalid whitespace in URL"; fi
work=$(mktemp -d "$parent/maven-ci.XXXXXXXX") || fail "cannot create isolated installer"
keep=false
cleanup() { if [ "$keep" = false ]; then rm -rf -- "$work"; fi; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
# curl's built-in bounded transient retries; checksum/unzip/Maven aren't retried.
curl --fail --silent --show-error --location --max-redirs 3 --proto '=https,http' --proto-redir '=https' \
    --connect-timeout 8 --max-time 35 --retry 2 --retry-max-time 85 --retry-connrefused \
    --output "$work/distribution.zip" -- "$url" || fail "distribution fetch failed"
printf '%s  %s\n' "$sha" "$work/distribution.zip" | sha256sum -c - >&2 ||
    fail "distribution SHA-256 mismatch"
unzip -q "$work/distribution.zip" -d "$work" || fail "cannot unpack the verified distribution"
bin="$work/${name%-bin.zip}/bin"
[ -x "$bin/mvn" ] || fail "verified ZIP did not contain its expected executable"
rm -- "$work/distribution.zip"
keep=true
printf '%s\n' "$bin"
