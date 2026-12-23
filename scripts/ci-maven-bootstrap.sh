#!/bin/sh
# Start only the pinned Maven in CI. Maven goals run in a separate step.
set -eu
fail() { printf 'Maven bootstrap: %s\n' "$*" >&2; exit 1; }
case "$#" in
    2|3) ;;
    *) fail "usage: $0 WRAPPER_PROPERTIES ABSOLUTE_RUNNER_TEMP [ABSOLUTE_APPROVED_ZIP]" ;;
esac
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
# Capture only the final HTTP status. Both sources must still pass the same pin.
# Central: at most 50s to start a retry, plus its 30s attempt.
# Archive: one 65s attempt, leaving about 35s of the 180s CI step for local work.
fetch_zip() {
    curl -q --fail --silent --show-error --location --max-redirs 3 --proto '=https,http' --proto-redir '=https' \
        --connect-timeout 8 --max-time "$2" --retry "$3" --retry-max-time "$4" --retry-connrefused \
        --output "$work/distribution.zip" --write-out '%{http_code}' -- "$1"
}
version=${name#apache-maven-}
version=${version%-bin.zip}
central="https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/$version/$name"
if [ "$#" -eq 3 ]; then
    # Explicit input only. Never fetch a replacement if the supplied ZIP is unusable.
    case "$3" in /*) ;; *) fail "approved ZIP path must be absolute" ;; esac
    [ -f "$3" ] && [ -r "$3" ] || fail "approved ZIP must be a readable file"
    # Check and unpack the same private copy, even if the source is replaced.
    cp "$3" "$work/distribution.zip" || fail "cannot copy approved ZIP"
elif status=$(fetch_zip "$url" 30 2 50); then
    :
else
    # Never substitute an operator-configured mirror, a non-release URL or a corrupt ZIP.
    case "$version:$status" in
        3.*:429)
            [ "$url" = "$central" ] || fail "distribution fetch failed (HTTP 429)"
            rm -f -- "$work/distribution.zip"
            printf '%s\n' 'Maven bootstrap: Central still returned HTTP 429; trying the same release in the Apache archive' >&2
            alternate="https://archive.apache.org/dist/maven/maven-3/$version/binaries/$name"
            status=$(fetch_zip "$alternate" 65 0 0) || fail "Apache archive fetch failed (HTTP ${status:-unknown})"
            ;;
        *) fail "distribution fetch failed (HTTP ${status:-unknown})" ;;
    esac
fi
printf '%s  %s\n' "$sha" "$work/distribution.zip" | sha256sum -c - >&2 ||
    fail "distribution SHA-256 mismatch"
unzip -q "$work/distribution.zip" -d "$work" || fail "cannot unpack the verified distribution"
bin="$work/${name%-bin.zip}/bin"
[ -x "$bin/mvn" ] || fail "verified ZIP did not contain its expected executable"
rm -- "$work/distribution.zip"
keep=true
printf '%s\n' "$bin"
