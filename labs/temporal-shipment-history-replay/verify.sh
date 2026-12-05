#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/../.." && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/temporal-replay.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$repo"
MAVEN_USER_HOME="$tmp/wrapper" ./mvnw -B -ntp -Dmaven.repo.local="$tmp/m2" \
   -Dlab.buildDir="$tmp/target" -f "$here/pom.xml" test
