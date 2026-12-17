#!/bin/sh
# Sourced only after the shared Nacos fixture is running.
mkdir "$tmp/classes"
classpath=
for jar in "$tmp"/lib/*.jar; do classpath="${classpath:+$classpath:}$jar"; done
if command -v javac >/dev/null; then
    javac --add-modules jdk.httpserver -cp "$classpath" -d "$tmp/classes"         "$lab/Gate.java" "$lab/OrdersReadiness.java"
else
    java -m jdk.compiler/com.sun.tools.javac.Main --add-modules jdk.httpserver         -cp "$classpath" -d "$tmp/classes" "$lab/Gate.java" "$lab/OrdersReadiness.java"
fi

probe() {
    path=$1 want=$2 wanted_body=$3
    code=$(curl --noproxy '*' -sS --max-time 3 -o "$tmp/response" -w '%{http_code}' "$app_url/$path")
    test "$code" = "$want"
    test "$(cat "$tmp/response")" = "$wanted_body"
}

check_service() {
    reason=$1 result_code=$2; shift 2
    rm -f -- "$tmp/start-gate"
    java --add-modules jdk.httpserver -Duser.home="$tmp/user" -cp "$tmp/classes:$tmp/lib/*"         OrdersReadiness "$base" "$@" "$tmp/start-gate" > "$tmp/readiness.log" 2>&1 &
    app_pid=$!
    app_port=
    n=0
    until [ -n "$app_port" ]; do
        n=$((n+1))
        if [ "$n" -gt 70 ] || ! kill -0 "$app_pid" 2>/dev/null; then cat "$tmp/readiness.log"; return 1; fi
        sleep 0.15
        app_port=$(sed -n 's/^PORT=\([0-9][0-9]*\)$/\1/p' "$tmp/readiness.log")
    done
    app_url=http://127.0.0.1:$app_port
    probe livez 200 alive
    probe readyz 503 'not ready'
    probe orders 503 'orders not served'
    touch "$tmp/start-gate"
    n=0
    until grep -Fxq "$reason" "$tmp/readiness.log"; do
        n=$((n+1))
        if [ "$n" -gt 90 ] || ! kill -0 "$app_pid" 2>/dev/null; then cat "$tmp/readiness.log"; return 1; fi
        sleep 0.15
    done
    probe livez 200 alive
    if [ "$result_code" = 200 ]; then
        probe readyz 200 ready
        probe orders 200 'orders accepted'
    else
        probe readyz 503 'not ready'
        probe orders 503 'orders not served'
    fi
    printf 'PASS %s: startup ready=503, live=200, final ready/orders=%s\n' "$reason" "$result_code"
    kill "$app_pid"
    wait "$app_pid" 2>/dev/null || :
    app_pid=
}

check_service 'BLOCKED missing-remote' 503 wrong.properties none deny
check_service 'BLOCKED unexpected-source' 503 orders.properties same deny
check_service 'READY source=remote' 200 orders.properties none deny
check_service 'READY source=approved-override' 200 orders.properties approved allow
