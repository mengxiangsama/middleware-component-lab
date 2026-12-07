#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
t=$(mktemp -d "${TMPDIR:-/tmp}/nginx-stock-read-fallback.XXXXXXXX")
trap 'rm -rf -- "$t"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
v=1.30.8
archive="$t/nginx-$v.tar.gz"
download() { curl -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 22 "$1" -o "$2"; }
download "https://nginx.org/download/nginx-$v.tar.gz" "$archive"
download "https://nginx.org/download/nginx-$v.tar.gz.asc" "$archive.asc"
# Import only the current release keys published by nginx.org into an isolated keyring.
for key in arut pluknet sb thresh sai; do
  download "https://nginx.org/keys/$key.key" "$t/$key.key"
  cat "$t/$key.key" >> "$t/release-keys.asc"
  printf '\n' >> "$t/release-keys.asc"
done
mkdir -m 700 "$t/gpg"
gpg --no-options --batch --homedir "$t/gpg" --dearmor --output "$t/release-keys.gpg" "$t/release-keys.asc"
gpg --no-options --batch --homedir "$t/gpg" --no-default-keyring --keyring "$t/release-keys.gpg" --verify "$archive.asc" "$archive"
tar -xzf "$archive" -C "$t"
src="$t/nginx-$v"
if ! (cd "$src"; ./configure --without-http_rewrite_module --without-http_gzip_module && make -j "${JOBS:-6}") >"$t/build.log" 2>&1; then
  tail -n 45 "$t/build.log" >&2
  exit 1
fi
"$src/objs/nginx" -v
mkdir "$t/proxy"
python3 -B "$here/verify.py" "$src/objs/nginx" "$t/proxy"
