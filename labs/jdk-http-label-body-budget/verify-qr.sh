#!/bin/sh
set -eu
lab=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/label-qr.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

fetch() {
    file="$tmp/${1##*/}"
    curl -qfsSL --proto '=https' --proto-redir '=https' --max-time 60 "https://repo.maven.apache.org/maven2/$1" -o "$file"
    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum < "$file")
    else
        actual=$(shasum -a 256 < "$file")
    fi
    [ "${actual%% *}" = "$2" ] || { echo "unexpected artifact" >&2; exit 1; }
}
fetch org/apache/pdfbox/pdfbox-app/3.0.5/pdfbox-app-3.0.5.jar d076467fd02214ebc7b5b9d5b3b9ac0891ef768168114ed8a4811b5d16606285
fetch com/google/zxing/core/3.5.3/core-3.5.3.jar 8d8064c1636fdaef7189dd9055c7d59950a8940a12f2293956446ec3c109fd82
fetch com/h2database/h2/2.4.240/h2-2.4.240.jar 29b70e427cc1c40cdc376283adbb0cc62853073797bb5fe5761f81fe73d57ce0
javac --release 21 --add-modules jdk.httpserver -proc:none -cp "$tmp/*" -d "$tmp" "$lab/LabelQr.java" "$lab/VerifyQr.java" "$lab/LabelQueue.java" "$lab/VerifyQueue.java" "$lab/VerifyQrQueue.java"
java -Djava.awt.headless=true -Duser.home="$tmp" -cp "$tmp:$tmp/*" VerifyQr
java --add-modules jdk.httpserver -Djava.awt.headless=true -Duser.home="$tmp" -cp "$tmp:$tmp/*" VerifyQrQueue "$tmp/db" "$lab/schema.sql"
