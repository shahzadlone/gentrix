#!/usr/bin/env bash
# run.sh android|cadence|browsers NEW_DIRECTORY or run.sh direct NEW_JSON
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
out=$(realpath -m "${2:?new output directory}")
[[ ! -e $out && -f ${IMAGE:?receipt kit}/boot.cpio ]]
case ${1:-} in
    android|cadence) [[ -S ${V:?isolated Android seat}/adb.sock ]]; runner=python3 ;;
    browsers|direct) V=$IMAGE; runner=${PHONE_PYTHON:?Playwright Python} ;;
    *) echo 'Use android, cadence, browsers or direct' >&2; exit 2 ;;
esac
run=("$here/measure.py" "$1")
if [[ $1 = direct ]]; then run=("$here/enrolled.py"); fi
if [[ $1 = cadence ]]; then run=("$here/cadence.py"); fi
work=$(mktemp -d "$V/c.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
export HOME=$work TMPDIR=$work
bash "$here/../../frontier/phone/certs.sh" 127.0.0.1 phone tablet
env -i LANG=C.UTF-8 PATH="$PATH" HOME="$work" TMPDIR="$work" V="$V" Q="${Q:?QEMU prefix}" IMAGE="$IMAGE" \
  GUEST_KERNEL="${GUEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}" \
  PYTHONPATH="${GHOSTTY_PREFIX:?native kit}/lib/python3.14/site-packages" \
  PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-}" WK_DEPS="${WK_DEPS:-}" \
  NODE_EXTRA_CA_CERTS="$work/root.pem" \
  unshare -Ucn --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
  ' isolated "$runner" -B "${run[@]}" "$out"
