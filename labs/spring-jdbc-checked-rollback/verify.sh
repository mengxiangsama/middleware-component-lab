#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/spring-checked-tx.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
base=https://repo.maven.apache.org/maven2
set --
for gav in \
  org/springframework/spring-context/6.2.19 \
  org/springframework/spring-aop/6.2.19 \
  org/springframework/spring-core/6.2.19 \
  org/springframework/spring-beans/6.2.19 \
  org/springframework/spring-expression/6.2.19 \
  org/springframework/spring-jdbc/6.2.19 \
  org/springframework/spring-tx/6.2.19 \
  org/springframework/spring-jcl/6.2.19 \
  io/micrometer/micrometer-observation/1.15.12 \
  io/micrometer/micrometer-commons/1.15.12 \
  com/h2database/h2/2.3.232
do
  v=${gav##*/}; n=${gav%/*}; n=${n##*/}
  set -- "$@" -o "$tmp/$n.jar" "$base/$gav/$n-$v.jar"
done
curl --parallel --parallel-max 3 --fail-early -fLsS --retry 2 --retry-delay 1 --connect-timeout 16 --max-time 30 "$@"
mkdir "$tmp/classes"
classpath=$(printf '%s:' "$tmp"/*.jar)
classpath=${classpath%:}
java -m jdk.compiler/com.sun.tools.javac.Main -cp "$classpath" -d "$tmp/classes" "$here/Verify.java"
java -cp "$tmp/classes:$classpath" Verify
