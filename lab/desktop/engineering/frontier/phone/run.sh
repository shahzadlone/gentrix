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
bash "$here/certs.sh" 192.0.2.1 phone tablet
# No interface, address or traffic control rule on the original host is touched.
env -i PATH="$PATH" HOME="$work" TMPDIR="$work" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
  LD_LIBRARY_PATH="${DEFRA_KIT:?}:${GHOSTTY_PREFIX:?}/lib" \
  PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:?}" NODE_EXTRA_CA_CERTS="$work/root.pem" \
  unshare -Ucn --keep-caps -- "${PHONE_PYTHON:?}" -B "$here/pair.py" "$bin" "$dest"
