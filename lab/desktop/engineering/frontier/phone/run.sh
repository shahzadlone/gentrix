#!/usr/bin/env bash
# Run unprivileged. All keys, network devices and the workspace are disposable.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
bin=$(realpath "${1:?workbench binaries}")
dest=$(realpath -m "${3:?new results directory}")
work=$(mktemp -d "${2:?short private scratch}/p.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
work=$(realpath "$work")
cd "$work"
export HOME=$work TMPDIR=$work
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 1 \
  -subj '/CN=Gentrix temporary lab root' -keyout root.key -out root.pem \
  -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'subjectKeyIdentifier=hash' \
  -addext 'keyUsage=critical,keyCertSign,cRLSign'
for name in host phone tablet; do
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
    -subj "/CN=$name" -keyout "$name.key" -out request -quiet
  if [[ $name = host ]]; then
    printf 'subjectAltName=IP:192.0.2.1\nextendedKeyUsage=serverAuth\n' >ext
  else
    printf 'extendedKeyUsage=clientAuth\n' >ext
  fi
  printf 'authorityKeyIdentifier=keyid:always\nsubjectKeyIdentifier=hash\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n' >>ext
  openssl x509 -req -days 1 -in request -CA root.pem -CAkey root.key \
    -extfile ext -out "$name.pem"
done
rm root.key request ext
# No interface, address or traffic control rule on the original host is touched.
env -i PATH="$PATH" HOME="$work" TMPDIR="$work" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
  LD_LIBRARY_PATH="${DEFRA_KIT:?}:${GHOSTTY_PREFIX:?}/lib" \
  PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:?}" NODE_EXTRA_CA_CERTS="$work/root.pem" \
  unshare -Ucn --keep-caps -- "${PHONE_PYTHON:?}" -B "$here/pair.py" "$bin" "$dest"
