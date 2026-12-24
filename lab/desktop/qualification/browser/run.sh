#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
src=$(cd "$(dirname "$0")" && pwd)
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS QT_AUTO_SCREEN_SCALE_FACTOR TRIAL_TEXTURE
export PYTHONPATH="$src/../../integrated:$src/../..:${PYTHONPATH:-}" PYTHONDONTWRITEBYTECODE=1
out=${1:?usage: run.sh NEW_OUTPUT_DIR VARIANTS_DIR [qt electron rune gpui]}
variants=$(realpath "$2")
shift 2
mkdir "$out"
export XDG_RUNTIME_DIR=$(mktemp -d)
export XAUTHORITY=$XDG_RUNTIME_DIR/auth HOME=$XDG_RUNTIME_DIR XDG_SESSION_TYPE=x11
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only
trap 'if [[ -n ${server:-} ]]; then kill "$server" 2>/dev/null || :; wait "$server" || :; fi; rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
[[ ! -e /tmp/.X11-unix/X197 && ! -e /tmp/.X197-lock ]] || exit 1
export DISPLAY=:197 GENTRIX_PRIVATE_DISPLAY=:197
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset >"$out/server.log" 2>&1 & server=$!
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
dbus-run-session --config-file="$src/../../session.conf" -- python3 -u "$src/probe.py" "$out" "$variants" "$@"
