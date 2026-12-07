#!/bin/sh
set -eu
umask 077
export LC_ALL=C
t=$(mktemp -d "${TMPDIR:-/tmp}/tls-chain-window.XXXXXX")
trap 'rm -rf -- "$t"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$t"

new_key='ec'
curve='ec_paramgen_curve:prime256v1'
openssl req -new -x509 -newkey "$new_key" -pkeyopt "$curve" -noenc     -keyout root.key -out root.pem -subj '/CN=Report test root' -days 30     -addext 'basicConstraints=critical,CA:TRUE,pathlen:1'     -addext 'keyUsage=critical,keyCertSign,cRLSign'
openssl req -new -newkey "$new_key" -pkeyopt "$curve" -noenc     -keyout intermediate.key -out intermediate.csr -subj '/CN=Report test intermediate'
cat >intermediate.ext <<'EXT'
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid:always
EXT
openssl x509 -req -in intermediate.csr -CA root.pem -CAkey root.key -set_serial 2     -out intermediate.pem -days 1 -extfile intermediate.ext

openssl req -new -newkey "$new_key" -pkeyopt "$curve" -noenc     -keyout leaf.key -out leaf.csr -subj '/CN=reports.lab.invalid'
cat >leaf.ext <<'EXT'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:reports.lab.invalid
authorityKeyIdentifier=keyid:always
EXT
openssl x509 -req -in leaf.csr -CA intermediate.pem -CAkey intermediate.key -set_serial 3     -out leaf.pem -days 10 -extfile leaf.ext

check_chain() {
    openssl verify -CAfile root.pem -no-CApath -no-CAstore -untrusted intermediate.pem       -purpose sslserver -verify_hostname reports.lab.invalid "$@" leaf.pem
}
check_chain
openssl x509 -in leaf.pem -noout -checkend 172800
if openssl x509 -in intermediate.pem -noout -checkend 172800; then
    echo "intermediate should expire in the window" >&2; exit 1
fi
future="$(( $(date +%s) + 172800 ))"
if check_chain -attime "$future" >failed.out 2>&1; then
    echo "expired chain unexpectedly passed" >&2; exit 1
fi
grep -F 'error 10 at 1 depth lookup: certificate has expired' failed.out
printf 'current_chain=PASS leaf_48h=PASS intermediate_48h=FAIL future_chain=FAIL(depth=1)\n'
