#!/bin/bash
# bash run.sh STAGE_BUILD GUEST_RUNTIME KEEPER NEW_OUT [--bracket|--broker [--fenced]] [client ...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
seat=$here/../../composition/live/run.sh
build=$(realpath "${1:?workspace build}")
runtime=$(realpath "${2:?guest runtime}")
keeper=$(realpath "${3:?keeper}")
mkdir "${4:?new private directory}"
out=$(realpath "$4")
shift 4
[[ -x $keeper && -x $runtime/node_modules/.bin/node && -f $build/sdk/bundle/roam.js ]]
# Private PID namespace includes detached keepers and presenters' children.
# Isolate even the X server's filesystem/abstract sockets and the loopback;
# the only writable project is the empty scratch tree, outside the checkout.
[[ $out != /tmp/* ]]
vars=()
for var in PATH PYTHONPATH LD_LIBRARY_PATH TRIAL_ELECTRON HISTORY_LAVAPIPE JAVA_HOME TCL_LIBRARY TK_LIBRARY; do
    if [[ -n ${!var:-} ]]; then vars+=(--setenv "$var" "${!var}"); fi
done
driver=$(sed 's|^driver=.*|driver=$MIXED_DRIVER|' "$seat")
probe=$here/probe.py
if [[ ${1:-} == --broker ]]; then probe=$here/broker.py; shift; fi
exec timeout -k 10s 420s bwrap --die-with-parent --unshare-net --unshare-pid --unshare-ipc \
    --ro-bind / / --dev-bind /dev /dev --proc /proc --tmpfs /tmp --tmpfs /dev/shm \
    --bind "$out" "$out" --chdir "$out" --clearenv "${vars[@]}" \
    --setenv LIVE_PATH xvfb --setenv GENTRIX_LIVE_DISPLAY 843 \
    --setenv GUEST_RUNTIME "$runtime" --setenv MIXED_DRIVER "$probe" \
    bash -c "$driver" "$seat" "$build" "$out/seat" "$keeper" "$@"
