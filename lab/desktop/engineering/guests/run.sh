#!/bin/bash
# LIVE_PATH=gpu|xvfb bash run.sh BUILD RUNTIME NEW_OUT [client ...]
set -euo pipefail
unset FLOEM_FORCE_TINY_SKIA
src=$(realpath "$(dirname "$0")")
seat=$src/../../composition/live/run.sh
export GUEST_RUNTIME=$(realpath "${2:?runtime from prepare.sh}")
export GUEST_DRIVER=$src/probe.py GENTRIX_LIVE_DISPLAY=755
if [[ ${LIVE_PATH:-gpu} == xvfb ]]; then GENTRIX_LIVE_DISPLAY=844; fi
build=$(realpath "${1:?matrix directory}")
export GUEST_SDK=$build/sdk
if [[ -d $GUEST_SDK/bundle ]]; then export GUEST_SDK=$GUEST_SDK/bundle; fi
export GUEST_RELEASE=$build/release
if [[ ! -d $GUEST_RELEASE ]]; then export GUEST_RELEASE=$build/packed; fi
[[ -x $GUEST_RUNTIME/gents && -x $GUEST_RUNTIME/node_modules/.bin/node && -f $GUEST_SDK/roam.js ]]
shift 2
# Keep the existing seat's cleanup, Xauthority and accelerator checks. No edits
# to the shared runner. Only this guest driver accepts the private :844 seat.
exec bash -c "$(sed -e 's|^driver=.*|driver=$GUEST_DRIVER|' -e '/screen =~ \^84/c\        [[ $screen == 844 ]] || exit 2' \
    -e 's|GENTRIX_SDK=$build/sdk/bundle|GENTRIX_SDK=$GUEST_SDK|' \
    -e 's|"$build/release"|"$GUEST_RELEASE"|' "$seat")" "$seat" "$build" "$@"
