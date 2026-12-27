#!/bin/bash
# Trusted local binaries only. No deployment, real desktop or user session bus.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
base=$(realpath "${1:?previous surface build}")
next=$(realpath "${2:?second build}")
keeper=$(realpath "${3:?keeper binary}")
mkdir "${4:?new private run directory}"
out=$(realpath "$4")
: "${GHOSTTY_PREFIX:?}" "${HISTORY_LAVAPIPE:?}" "${TRIAL_ELECTRON:?}"
[[ ! -e /tmp/.X11-unix/X890 && ! -e /tmp/.X890-lock ]]
unset WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS
export DISPLAY=:890 XAUTHORITY=$out/auth XDG_RUNTIME_DIR=$out/seat HOME=$out/home
export XDG_SESSION_TYPE=x11 GDK_BACKEND=x11 GSETTINGS_BACKEND=memory LC_ALL=C.UTF-8
mkdir "$XDG_RUNTIME_DIR" "$HOME"
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
mkfifo "$out/ready"
exec 4<>"$out/ready"
Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset \
    -displayfd 3 3>&4 4>&- >"$out/xvfb.log" 2>&1 & server=$!
cleanup() {
    kill "$server" 2>/dev/null || :
    wait "$server" || :
    rm -f -- "$XAUTHORITY" "$out/ready"
}
trap cleanup EXIT
read -t 8 -r display <&4 && [[ $display == 890 ]] || exit 1
exec 4>&-
dbus-run-session --config-file="$here/../../../session.conf" -- \
    python3 -B "$here/rehearse.py" "$base" "$next" "$keeper" "$out" "$server" >"$out/private.log" 2>&1
