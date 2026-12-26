#!/bin/bash
# Reuse the normal isolated X11 seat, changing only its Python entry point.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
seat=$here/../../composition/live/run.sh
unset GENTRIX_RETURN_CRASH GENTRIX_RETURN_BOUNDARY
case ${1:-} in
    normal|fault|tk|handoff|gate) export GENTRIX_RETURN_DRIVER=$here/$1.py ;;
    renderer) export GENTRIX_RETURN_DRIVER=$here/fault.py GENTRIX_RETURN_CRASH=1 ;;
    boundary) export GENTRIX_RETURN_DRIVER=$here/handoff.py GENTRIX_RETURN_BOUNDARY=1 ;;
    *) echo "Usage: bash run.sh {normal|fault|tk|handoff|renderer|boundary|gate} BUILD NEW_PRIVATE_DIRECTORY KEEPER" >&2; exit 2 ;;
esac
shift
[[ $# == 3 && -x $3 && ! -e $2 ]]
export LIVE_PATH=xvfb GENTRIX_LIVE_DISPLAY=842 FLOEM_FORCE_TINY_SKIA=1
unset GENTRIX_TRIAL_PORT GENTRIX_KEY_HOLD_MS
program=$(sed 's|^driver=\$src/probe.py$|driver=$GENTRIX_RETURN_DRIVER|' "$seat")
[[ $program == *'driver=$GENTRIX_RETURN_DRIVER'* ]]
exec bash -c "$program" "$seat" "$@"
