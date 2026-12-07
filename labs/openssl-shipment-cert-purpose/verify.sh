#!/bin/sh
set -eu
tmp=$(mktemp -d "${TMPDIR:-/tmp}/openssl-role-purpose.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$tmp"

openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -subj /CN=Parcel-Lab-CA -days 2 -keyout ca.key -out ca.pem \
  -addext 'basicConstraints=critical,CA:TRUE' \
  -addext 'keyUsage=critical,keyCertSign,cRLSign' >keygen.log 2>&1

issue() {
  name=$1
  role=$2
  serial=$3
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
    -subj "/CN=$name.invalid" -keyout "$name.key" -out "$name.csr" >>keygen.log 2>&1
  {
    printf '%s\n' 'basicConstraints=critical,CA:FALSE' 'keyUsage=critical,digitalSignature'
    printf 'extendedKeyUsage=critical,%s\n' "$role"
    printf 'subjectAltName=DNS:%s.invalid\n' "$name"
  } > "$name.ext"
  openssl x509 -req -in "$name.csr" -CA ca.pem -CAkey ca.key -set_serial "$serial" \
    -days 1 -extfile "$name.ext" -out "$name.pem" >>keygen.log 2>&1
}
issue gateway serverAuth 101
issue scanner clientAuth 102

export LC_ALL=C
openssl version
openssl verify -CAfile ca.pem gateway.pem scanner.pem
openssl verify -CAfile ca.pem -purpose sslserver -verify_hostname gateway.invalid gateway.pem
openssl verify -CAfile ca.pem -purpose sslclient scanner.pem
reject() {
  if openssl verify -CAfile ca.pem -purpose "$1" "$2" >reject.log 2>&1; then
    printf 'unexpected success: %s %s\n' "$1" "$2" >&2
    exit 1
  fi
  grep -qi 'unsuitable certificate purpose' reject.log
  printf 'wrong role rejected: %s %s\n' "$1" "$2"
}
reject sslclient gateway.pem
reject sslserver scanner.pem
