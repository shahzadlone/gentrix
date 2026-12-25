#!/bin/bash
# bash run.sh MATRIX_BUILD NEW_PRIVATE_OUTPUT [client ...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?matrix staging directory}")
mkdir "${2:?new output directory}"
out=$(realpath "$2")
shift 2
screen=${EDITOR_DISPLAY:-771}
[[ $screen =~ ^77[12]$ && ! -e /tmp/.X11-unix/X$screen && ! -e /tmp/.X$screen-lock ]]
mkdir "$out/home" "$out/seat"
export XAUTHORITY=$out/auth DISPLAY=:$screen
cd "$out/home"
export HOME=$PWD TMPDIR=$PWD XDG_RUNTIME_DIR=$out/seat
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
Xvfb "$DISPLAY" -screen 0 1344x900x24 -nolisten tcp -noreset -auth "$XAUTHORITY" >"$out/display.log" 2>&1 & server=$!
cleanup() {
    kill "$server" 2>/dev/null || :
    wait "$server" || :
    rm -rf -- "$out/home" "$out/seat" "$XAUTHORITY"
}
trap cleanup EXIT
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
kill -0 "$server"
env -i HOME="$HOME" TMPDIR="$HOME" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" XDG_SESSION_TYPE=x11 \
    DISPLAY="$DISPLAY" XAUTHORITY="$XAUTHORITY" GENTRIX_PRIVATE_DISPLAY="$DISPLAY" GENTRIX_BACKEND=xvfb \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$HOME/no-system" PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" \
    PYTHONPATH="${PYTHONPATH:-}" PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory \
    TCL_LIBRARY="${TCL_LIBRARY:-}" TK_LIBRARY="${TK_LIBRARY:-}" \
    GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1 QT_QPA_PLATFORM=xcb \
    QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 \
    VK_DRIVER_FILES="${HISTORY_LAVAPIPE:?}" TRIAL_OWNER="$build/owner" TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" \
    dbus-run-session --config-file="$here/../../session.conf" -- python3 "$here/probe.py" "$build/release" "$out" "$@"
