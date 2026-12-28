#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
bin=$(realpath "${1:?workbench binaries}")
out=$(realpath -m "${3:?new output directory}")
work=$(mktemp -d "${2:?short scratch directory}/n.XXXXXX")
work=$(realpath "$work")
trap 'rm -rf -- "$work"' EXIT
[[ -S ${V:?Android kit}/adb.sock ]]
cd "$work"
export HOME=$work TMPDIR=$work
bash "$here/../../frontier/phone/certs.sh" 127.0.0.1 phone
env -i PATH="$PATH" HOME="$work" TMPDIR="$work" LANG=C.UTF-8 V="$V" \
  LD_LIBRARY_PATH="${DEFRA_KIT:?}:${GHOSTTY_PREFIX:?}/lib" PYTHONPATH="$GHOSTTY_PREFIX/lib/python3.14/site-packages" \
  unshare -Ucn --keep-caps -- bash -ec '
    ip link set lo up
    coproc TRIAL { exec setpriv --ambient-caps=-all --inh-caps=-all python3 -B "$@"; }
    pid=$TRIAL_PID
    while read -r rtt; do
        case "$rtt" in 2|90|220|360) ;; *) exit 2;; esac
        tc qdisc replace dev lo root netem delay "$((rtt/2))ms"
        echo applied >&"${TRIAL[1]}"
    done <&"${TRIAL[0]}"
    wait "$pid"
  ' isolated "$here/trial.py" "$bin" "$out"
