#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
t=$(mktemp -d "${TMPDIR:-/tmp}/carrier-spi.XXXXXX")
trap 'rm -rf -- "$t"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$t"
mkdir -p compiled east/META-INF/services west/META-INF/services fat/META-INF/services
java -m jdk.compiler/com.sun.tools.javac.Main -d compiled "$here/Verify.java"
jar() { java -m jdk.jartool/sun.tools.jar.Main "$@"; }

svc='META-INF/services/Verify$Carrier'
printf '%s\n' 'Verify$East' >"east/$svc"
printf '%s\n' 'Verify$West' >"west/$svc"
jar --create --file core.jar -C compiled Verify.class -C compiled 'Verify$Carrier.class'
jar --create --file east.jar -C compiled 'Verify$East.class' -C east "$svc"
jar --create --file west.jar -C compiled 'Verify$West.class' -C west "$svc"
expected='{east=900, west=1500}'
test "$(java -cp core.jar:east.jar:west.jar Verify)" = "$expected"

# Packaging copies class files correctly but overwrites the service descriptor.
cp "east/$svc" "fat/$svc"
cp "west/$svc" "fat/$svc"
jar --create --file broken.jar -C compiled . -C fat "$svc"
jar --list --file broken.jar > contents
grep -Fx 'Verify$East.class' contents >/dev/null
grep -Fx 'Verify$West.class' contents >/dev/null
if java -cp broken.jar Verify >broken.out 2>&1; then
    echo "missing provider was accepted" >&2
    exit 1
fi
grep -F 'incomplete carrier discovery: {west=1500}' broken.out >/dev/null

# Merge provider configuration resources instead of picking the last file.
cat "east/$svc" "west/$svc" >"fat/$svc"
jar --create --file merged.jar -C compiled . -C fat "$svc"
test "$(java -cp merged.jar Verify)" = "$expected"
printf 'separate=%s overwritten=REJECTED(west-only) merged=%s\n' "$expected" "$expected"
