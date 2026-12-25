#!/bin/bash
# bash run.sh MATRIX_BUILD keep|evict|snapshot|redraw NEW_PRIVATE_OUTPUT [client ...]
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?matrix staging}")
case ${2:?policy} in
    keep|snapshot) n=783;;
    evict|redraw) n=784;;
    *) exit 2;;
esac
policy=$2
mkdir "${3:?new private output directory}"
out=$(realpath "$3")
shift 3
[[ ! -e /tmp/.X11-unix/X$n && ! -e /tmp/.X$n-lock ]]
export DISPLAY=:$n HOME=$out/home XAUTHORITY=$out/auth XDG_RUNTIME_DIR=$out/seat
mkdir "$HOME" "$XDG_RUNTIME_DIR"
cd "$HOME"
export TMPDIR=$HOME
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset >"$out/x.log" 2>&1 & server=$!
cleanup() {
    kill "$server" 2>/dev/null || :
    wait "$server" || :
    rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$XAUTHORITY"
}
trap cleanup EXIT
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
kill -0 "$server"
lib=$(dirname "$(command -v Xvfb)")/../lib
pylib="$lib/$(python3 -B -c 'import sys;print("python%d.%d"%sys.version_info[:2])')/site-packages"
env -i HOME="$HOME" TMPDIR="$HOME" DISPLAY="$DISPLAY" XAUTHORITY="$XAUTHORITY" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
  XDG_SESSION_TYPE=x11 GENTRIX_PRIVATE_DISPLAY="$DISPLAY" GENTRIX_BACKEND=xvfb DBUS_SYSTEM_BUS_ADDRESS="unix:path=$HOME/no-system" \
  PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="$pylib${PYTHONPATH:+:$PYTHONPATH}" \
  PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 BUDGET_WITNESS="${BUDGET_WITNESS:-0}" \
  TK_LIBRARY="${TK_LIBRARY:-}" GSETTINGS_BACKEND=memory QT_QPA_PLATFORM=xcb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 \
  WINIT_X11_SCALE_FACTOR=1 RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 \
  VK_DRIVER_FILES="${HISTORY_LAVAPIPE:?}" TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" GENTRIX_CHAT="$build/chat/dist" GENTRIX_SDK="$build/sdk/bundle" \
  dbus-run-session --config-file="$src/../../session.conf" -- python3 "$src/probe.py" "$build/release" "$policy" "$out" "$server" "$@"
