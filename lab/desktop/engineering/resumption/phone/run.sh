#!/bin/bash
# Start continuity/phone/android.sh in a fresh private V first. Uses no host ADB port.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
out=$(realpath -m "${1:?new output directory}")
[[ ! -e $out && -f ${IMAGE:?receipt kit}/boot.cpio ]]
if [[ ${2:-} == --windows ]]; then
    run=("${PHONE_PYTHON:?Playwright Python}" -B "$here/windows.py")
    V=$IMAGE
else
    [[ -S ${V:?private seat}/adb.sock ]]
    run=(python3 -B "$here/return_test.py")
fi
work=$(mktemp -d "$V/p.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
export HOME=$work TMPDIR=$work
bash "$here/../../frontier/phone/certs.sh" 127.0.0.1 phone tablet
env -i LANG=C.UTF-8 PATH="$PATH" HOME="$work" TMPDIR="$work" V="$V" Q="${Q:?QEMU prefix}" IMAGE="$IMAGE" \
  GUEST_KERNEL="${GUEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}" \
  PYTHONPATH="${GHOSTTY_PREFIX:?native kit}/lib/python3.14/site-packages" \
  NODE_EXTRA_CA_CERTS="$work/root.pem" PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-}" \
  unshare -Ucn --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
  ' isolated "${run[@]}" "$out"
