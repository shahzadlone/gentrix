#!/usr/bin/env bash
# Invoked in a private, disposable lab directory.
set -euo pipefail
umask 077
ip=$1; shift
[[ ! -e root.key && ! -e root.pem ]]
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 1 \
  -subj '/CN=Gentrix temporary lab root' -keyout root.key -out root.pem \
  -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'subjectKeyIdentifier=hash' \
  -addext 'keyUsage=critical,keyCertSign,cRLSign'
for name in host "$@"; do
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
    -subj "/CN=$name" -keyout "$name.key" -out request -quiet
  if [[ $name = host ]]; then
    printf 'subjectAltName=IP:%s\nextendedKeyUsage=serverAuth\n' "$ip" >ext
  else
    printf 'extendedKeyUsage=clientAuth\n' >ext
  fi
  printf 'authorityKeyIdentifier=keyid:always\nsubjectKeyIdentifier=hash\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n' >>ext
  openssl x509 -req -days 1 -in request -CA root.pem -CAkey root.key \
    -extfile ext -out "$name.pem"
done
rm root.key request ext
