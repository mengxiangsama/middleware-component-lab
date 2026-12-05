#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/shedlock-expiry.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2
set --
for gav in \
  net/javacrumbs/shedlock/shedlock-core/7.12.0 \
  net/javacrumbs/shedlock/shedlock-provider-jdbc-template/7.12.0 \
  net/javacrumbs/shedlock/shedlock-sql-support/7.12.0 \
  org/springframework/spring-jdbc/6.2.19 \
  org/springframework/spring-core/6.2.19 \
  org/springframework/spring-beans/6.2.19 \
  org/springframework/spring-tx/6.2.19 \
  org/springframework/spring-jcl/6.2.19 \
  com/h2database/h2/2.3.232 \
  org/slf4j/slf4j-api/2.0.17 \
  org/slf4j/slf4j-nop/2.0.17
do
  v=${gav##*/}; n=${gav%/*}; n=${n##*/}
  set -- "$@" -o "$tmp/$n.jar" "$base/$gav/$n-$v.jar"
done
curl --parallel --parallel-max 4 --fail-early -fLsS --connect-timeout 8 --max-time 25 "$@"
java -cp "$tmp/*" "$here/Verify.java"
