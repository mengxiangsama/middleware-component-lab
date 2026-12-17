#!/bin/sh
set -eu
case "${1:-}" in
    ""|--readiness|--promotion-authority) test "$#" -le 1 ;;
    *) echo "usage: verify.sh [--readiness|--promotion-authority]" >&2; exit 2 ;;
esac
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/nacos-startup.XXXXXXXX")
pid=
app_pid=
cleanup() {
    if [ -n "$app_pid" ]; then kill "$app_pid" 2>/dev/null || :; wait "$app_pid" 2>/dev/null || :; fi
    if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || :; wait "$pid" 2>/dev/null || :; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
archive=${NACOS_LAB_ARCHIVE:-$tmp/nacos.tar.gz}
if [ -z "${NACOS_LAB_ARCHIVE:-}" ]; then
    curl -fLsS --connect-timeout 10 --max-time 120 \
        https://github.com/alibaba/nacos/releases/download/3.3.1/nacos-server-3.3.1.tar.gz -o "$archive"
fi
printf '%s  %s\n' e6fb1012f4ccc5822837fbdf3b9ccf295b9a947f092744b8f45158cb40c7762b "$archive" | sha256sum -c -
tar -xzf "$archive" -C "$tmp"
home=$tmp/nacos
port=$(python3 - <<'PY'
from contextlib import ExitStack
import socket
for p in range(32848, 42900, 17):
    with ExitStack() as stack:
        try:
            for x in (p, p+1000, p+1001):
                s=stack.enter_context(socket.socket())
                s.bind(("127.0.0.1",x))
        except OSError:
            continue
        print(p)
        break
else:
    raise SystemExit("no available port tuple")
PY
)
mkdir "$tmp/user" "$tmp/lib"
python3 - "$home/target/nacos-server.jar" "$tmp/lib" <<'PY'
from pathlib import Path
import sys
import zipfile
names = ("spring-boot-4.0.9", "spring-context-7.0.10", "spring-core-7.0.10",
         "spring-aop-7.0.10", "spring-beans-7.0.10", "spring-expression-7.0.10",
         "commons-logging-1.3.6", "micrometer-observation-1.16.8", "micrometer-commons-1.16.8",
         "jackson-core-3.1.7", "jackson-databind-3.1.7", "jackson-annotations-2.21")
with zipfile.ZipFile(sys.argv[1]) as z:
    for name in names:
        filename = name + ".jar"
        (Path(sys.argv[2])/filename).write_bytes(z.read("BOOT-INF/lib/" + filename))
PY
(
    cd "$home"
    exec java -Xms128m -Xmx512m -Duser.home="$tmp/user" -Dnacos.standalone=true \
        -Dnacos.deployment.type=server -Dnacos.home="$home" -Dnacos.inetutils.ip-address=127.0.0.1 \
        -Dnacos.remote.grpc.listen.ip=127.0.0.1 \
        -Dloader.path="$home/plugins,$home/plugins/health,$home/plugins/cmdb,$home/plugins/selector" \
        -jar target/nacos-server.jar --spring.config.additional-location="file:$home/conf/" \
        --nacos.server.main.port="$port" --server.address=127.0.0.1 \
        --nacos.core.auth.enabled=false --nacos.core.auth.admin.enabled=false \
        --nacos.core.auth.console.enabled=false \
        --nacos.plugin.auth.nacos.token.secret.key="$(openssl rand -base64 32)" \
        --nacos.core.auth.server.identity.key="lab-$(openssl rand -hex 8)" \
        --nacos.core.auth.server.identity.value="$(openssl rand -hex 16)"
) > "$tmp/server.log" 2>&1 &
pid=$!
base=http://127.0.0.1:$port
n=0
until curl --noproxy '*' -fsS --max-time 2 "$base/nacos/v3/admin/core/state/readiness" 2>/dev/null |
    grep -Eq '"data"[[:space:]]*:[[:space:]]*"ok"'; do
    n=$((n+1))
    if [ "$n" -ge 45 ] || ! kill -0 "$pid" 2>/dev/null; then tail -35 "$tmp/server.log" >&2; exit 1; fi
    sleep 1
done
curl --noproxy '*' -fsS --max-time 4 "$base/nacos/v3/admin/core/state" |
    grep -Eq '"version"[[:space:]]*:[[:space:]]*"3\.3\.1"'
if [ "${1:-}" = --promotion-authority ]; then
    TMPDIR="$tmp" NACOS_LAB_BASE="$base" NACOS_LAB_JAVA_LIB="$tmp/lib" \
        sh "$lab/../mysql-promotion-release-authority/verify.sh" --nacos
    exit 0
fi
printf 'gate.revision=12\ngate.datasource=orders-primary\ngate.redis=orders-cache\n' > "$tmp/remote.properties"
curl --noproxy '*' -fsS --max-time 5 "$base/nacos/v3/admin/cs/config" \
    -d namespaceId=public -d groupName=ORDERS -d dataId=orders.properties \
    --data-urlencode "content@$tmp/remote.properties" |
    python3 -c 'import json,sys;p=json.load(sys.stdin);assert p["code"]==0 and p["data"] is True,p'
if [ "${1:-}" = --readiness ]; then
    . "$lab/verify_readiness.sh"
    exit 0
fi
run() {
    expected_code=$1; expected_reason=$2; shift 2
    actual_code=0
    java -Duser.home="$tmp/user" --class-path "$tmp/lib/*" "$lab/Gate.java" "$base" "$@" \
        > "$tmp/app.log" 2>&1 || actual_code=$?
    if [ "$actual_code" -ne "$expected_code" ] || ! grep -Fx "$expected_reason" "$tmp/app.log"; then
        cat "$tmp/app.log" >&2; exit 1
    fi
}
run 0 'READY source=remote' orders.properties none deny
run 2 'BLOCKED missing-remote' wrong.properties none deny
run 2 'BLOCKED unexpected-source' orders.properties local deny
run 0 'READY source=approved-override' orders.properties approved allow
run 2 'BLOCKED rejected-override' orders.properties local allow
run 2 'BLOCKED unexpected-source' orders.properties same deny
