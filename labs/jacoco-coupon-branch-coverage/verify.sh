#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/jacoco-coupon-branches.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
jars=${LAB_JACOCO_DIR:-$tmp}
if test -z "${LAB_JACOCO_DIR:-}"; then
  base=https://repo.maven.apache.org/maven2/org/jacoco
  curl -fLsS --max-time 20 "$base/org.jacoco.agent/0.8.14/org.jacoco.agent-0.8.14-runtime.jar" -o "$jars/agent.jar"
  curl -fLsS --max-time 20 "$base/org.jacoco.cli/0.8.14/org.jacoco.cli-0.8.14-nodeps.jar" -o "$jars/cli.jar"
fi
printf '%s  %s\n' 3fb76eea65f81bd9415202bab34b6571728841dff1ab8e6bbe81adc2e299face "$jars/agent.jar" \
    811c7f8c6b358c5d68a8973cfa867f6892be7a671b697a4b13c4b447e6daf75c "$jars/cli.jar" | sha256sum -c -
mkdir "$tmp/classes"
java -m jdk.compiler/com.sun.tools.javac.Main -g -d "$tmp/classes" "$lab/Coupon.java" "$lab/Verify.java"
for mode in one both; do
  java "-javaagent:$jars/agent.jar=destfile=$tmp/$mode.exec,append=false,includes=Coupon" \
    -cp "$tmp/classes" Verify "$mode"
  java -jar "$jars/cli.jar" report "$tmp/$mode.exec" --classfiles "$tmp/classes/Coupon.class" \
    --sourcefiles "$lab" --xml "$tmp/$mode.xml"
done
python3 - "$tmp" <<'PY'
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

def read(mode):
    root = ET.parse(Path(sys.argv[1]) / f"{mode}.xml")
    method = root.find(".//class[@name='Coupon']/method[@name='canUse']")
    assert method is not None
    return {c.get("type"): (int(c.get("covered")), int(c.get("missed"))) for c in method.findall("counter")}

one, both = read("one"), read("both")
assert one["LINE"] == both["LINE"] == (1, 0), (one, both)
assert one["BRANCH"] == (1, 1) and both["BRANCH"] == (2, 0), (one, both)
print("Coupon.canUse: 100.00 qualifies; 99.99 does not. "
      "one-case LINE 1/1 BRANCH 1/2; two-case LINE 1/1 BRANCH 2/2")
PY
