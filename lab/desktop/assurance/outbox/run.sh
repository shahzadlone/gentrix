#!/bin/bash
# bash run.sh MATRIX_BUILD 805|806 NEW_PRIVATE_DIR [client ...]
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?matrix build}")
seat=${2:?private display number}
[[ $seat == 805 || $seat == 806 ]]
[[ ! -e /tmp/.X11-unix/X$seat && ! -e /tmp/.X$seat-lock ]]
mkdir "${3:?new private directory}"
out=$(realpath "$3")
shift 3
mkdir "$out"/{home,seat,tmp}
private=(env -i "PATH=$PATH" "LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}" "JAVA_HOME=${JAVA_HOME:-}"
    "PYTHONPATH=${PYTHONPATH:-}" "GI_TYPELIB_PATH=${GI_TYPELIB_PATH:-}"
    "TRIAL_ELECTRON=${TRIAL_ELECTRON:?}" "TK_LIBRARY=${TK_LIBRARY:?}"
    "HOME=$out/home" "XDG_RUNTIME_DIR=$out/seat" "TMPDIR=$out/tmp" "XAUTHORITY=$out/auth"
    "DISPLAY=:$seat" "GENTRIX_PRIVATE_DISPLAY=:$seat" "VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}"
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GENTRIX_BACKEND=xvfb RUNE_UNIX_BACKEND=x11
    RUNE_CPU_FIRST=only LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONDONTWRITEBYTECODE=1
    XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
    QT_QPA_PLATFORM=xcb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1)
touch "$out/auth"
"${private[@]}" xauth add ":$seat" . "$(mcookie)"
"${private[@]}" Xvfb ":$seat" -screen 0 1344x900x24 -auth "$out/auth" -nolisten tcp -noreset >"$out/xvfb.log" 2>&1 &
xserver=$!
cleanup() {
    kill "$xserver" 2>/dev/null || :
    wait "$xserver" || :
    rm -rf -- "$out"/{home,seat,tmp,auth}
}
trap cleanup EXIT
"${private[@]}" timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
"${private[@]}" glxinfo -B >"$out/gl.txt"
grep llvmpipe "$out/gl.txt"
"${private[@]}" dbus-run-session --config-file="$src/../../session.conf" -- \
    unshare -Ucn --keep-caps sh -ec 'ip link set lo up; exec setpriv --inh-caps=-all --ambient-caps=-all "$@"' outbox \
    python3 "$src/driver.py" "$out" "$build/release" "$@"
