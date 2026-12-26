#!/bin/bash
# bash run.sh MATRIX_BUILD 821|822|823|824 FRESH_SCRATCH [client ...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?matrix staging directory}")
seat=${2:?private display}
[[ $seat =~ ^82[1-4]$ && ! -e /tmp/.X11-unix/X$seat && ! -e /tmp/.X$seat-lock ]]
mkdir "${3:?new output directory}"
out=$(realpath "$3")
shift 3
mkdir "$out"/{home,seat,tmp}
cd "$out/home"
launch=(env -i "HOME=$PWD" "TMPDIR=$out/tmp" "XDG_RUNTIME_DIR=$out/seat" XDG_SESSION_TYPE=x11
    "DISPLAY=:$seat" "XAUTHORITY=$out/auth" "GENTRIX_PRIVATE_DISPLAY=:$seat" GENTRIX_BACKEND=xvfb
    "DBUS_SYSTEM_BUS_ADDRESS=unix:path=$PWD/no-system" "PATH=$PATH" "LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}"
    "PYTHONPATH=${PYTHONPATH:-}" PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory
    "TCL_LIBRARY=${TCL_LIBRARY:-}" "TK_LIBRARY=${TK_LIBRARY:?}" GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1
    WINIT_X11_SCALE_FACTOR=1 QT_QPA_PLATFORM=xcb QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 RUNE_UNIX_BACKEND=x11
    RUNE_CPU_FIRST=only LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 "VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}"
    "TRIAL_OWNER=$build/owner" "TRIAL_ELECTRON=${TRIAL_ELECTRON:?}")
touch "$out/auth"
"${launch[@]}" xauth add ":$seat" . "$(mcookie)"
"${launch[@]}" Xvfb ":$seat" -screen 0 1344x900x24 -nolisten tcp -noreset -auth "$out/auth" >"$out/display.log" 2>&1 & server=$!
cleanup() {
    kill "$server" 2>/dev/null || :
    wait "$server" || :
    rm -rf -- "$out/home" "$out/seat" "$out/tmp" "$out/auth"
}
trap cleanup EXIT
"${launch[@]}" timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
kill -0 "$server"
"${launch[@]}" dbus-run-session --config-file="$here/../../session.conf" -- \
    python3 "$here/probe.py" "$build/release" "$out" "$@"
