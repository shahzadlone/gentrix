#!/bin/bash
# bash run.sh BUILD KEEPER NEW_PRIVATE_OUTPUT [client ...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
release=$(realpath -e "${1:?engineering build}/release")
keeper=$(realpath -e "${2:?keeper executable}")
mkdir "${3:?fresh private output}"
out=$(realpath "$3")
shift 3
[[ ! -e /tmp/.X11-unix/X871 && ! -e /tmp/.X871-lock ]]
private=$(mktemp -d "$out/seat.XXXXXXXX")
cleanup() {
    if [[ -n ${server:-} ]]; then kill "$server" 2>/dev/null || :; wait "$server" || :; fi
    rm -rf -- "$private"
}
trap cleanup EXIT
cd "$private"
mkdir home runtime
# No inherited desktop, browser profile, session bus or account environment.
seat=(env -i PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="${PYTHONPATH:-}"
    HOME="$private/home" TMPDIR="$private" XDG_RUNTIME_DIR="$private/runtime" XAUTHORITY="$private/auth"
    DISPLAY=:871 GENTRIX_PRIVATE_DISPLAY=:871 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
    TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" VK_DRIVER_FILES="${HISTORY_LAVAPIPE:?}"
    XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory PYTHONDONTWRITEBYTECODE=1
    GENTRIX_BACKEND=xvfb LIBGL_ALWAYS_SOFTWARE=1 RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only LP_NUM_THREADS=2
    QT_QPA_PLATFORM=xcb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1)
for key in TCL_LIBRARY TK_LIBRARY; do
    if [[ -n ${!key:-} ]]; then seat+=("$key=${!key}"); fi
done
touch auth
"${seat[@]}" xauth add :871 . "$(mcookie)"
"${seat[@]}" Xvfb :871 -screen 0 1344x900x24 -auth "$private/auth" -nolisten tcp -noreset >"$out/xvfb.log" 2>&1 & server=$!
"${seat[@]}" timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
kill -0 "$server"
"${seat[@]}" glxinfo -B | grep 'llvmpipe'
"${seat[@]}" dbus-run-session --config-file="$here/../../session.conf" -- \
    python3 -B "$here/drive.py" "$release" "$keeper" "$out/results.json" "$@" 2>"$out/private.log"
