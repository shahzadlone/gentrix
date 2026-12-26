#!/bin/bash
# Creates its own X server; never aim keyboard or mouse events at a user's desktop.
set -euo pipefail
umask 077
ulimit -c 0
out=${1:?usage: measure.sh NEW_OUTPUT_DIR [--bridge|--load|--selection|--inspect|--mixed|--remote|--resilience|--endurance|--relocation|--inputlab|--wide|--matrix|--effects|--replay|--prism] [driver options]}
shift
mkdir "$out"
out=$(realpath "$out")
src=$(cd "$(dirname "$0")" && pwd)
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR TRIAL_TEXTURE
export GENTRIX_BACKEND=${GENTRIX_BACKEND:-xvfb}
export XDG_RUNTIME_DIR=$(mktemp -d)
export XAUTHORITY=$XDG_RUNTIME_DIR/auth HOME=$XDG_RUNTIME_DIR XDG_SESSION_TYPE=x11
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONDONTWRITEBYTECODE=1 GSETTINGS_BACKEND=memory
trap 'if [[ -n ${server:-} ]]; then kill "$server" 2>/dev/null || :; wait "$server" || :; fi; rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
screen=191
geometry=1344x900
driver=measure
case "${1:-}" in
    --bridge) driver=bridge; shift ;;
    --load) driver=../qualification/load/study; shift ;;
    --selection) driver=../next/selection/study; shift ;;
    --wide) driver=../wide/study; screen=209; shift ;;
    --matrix) driver=../matrix/study; screen=211; shift ;;
    --effects) driver=../effects/study; screen=213; shift ;;
    --replay) driver=../effects/replay; screen=215; shift ;;
    --prism) driver=../composition/prism/testbed; screen=217; shift ;;
    --inspect) driver=../next/inspect/study; screen=193; shift ;;
    --mixed) driver=../next/mixed/study; geometry=2304x900; shift ;;
    --remote) driver=../next/remote/study; screen=195; shift ;;
    --resilience) driver=../next/resilience/study; screen=201; shift ;;
    --endurance) driver=../next/endurance/study; screen=203; shift ;;
    --relocation) driver=../next/relocation/study; screen=205; shift ;;
    --inputlab) driver=../next/inputlab/study; screen=207; shift ;;
esac
if [[ $driver == ../wide/study && ${1:-} == --focus-probe && ${2:-} == pair ]]; then geometry=2304x900; fi
if [[ $GENTRIX_BACKEND == gpu ]]; then screen=$((screen+1)); fi
if [[ -n ${GENTRIX_LAB_DISPLAY:-} ]]; then
    [[ $GENTRIX_LAB_DISPLAY =~ ^[2-9][0-9][0-9]$ ]] || exit 1
    screen=$GENTRIX_LAB_DISPLAY
fi
if [[ -e /tmp/.X11-unix/X$screen || -e /tmp/.X$screen-lock ]]; then echo "Display :$screen in use" >&2; exit 1; fi
export DISPLAY=:$screen GENTRIX_PRIVATE_DISPLAY=:$screen
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
case "$GENTRIX_BACKEND" in
  xvfb)
    export LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only
    Xvfb "$DISPLAY" -screen 0 "${geometry}x24" -auth "$XAUTHORITY" -nolisten tcp -noreset >"$out/server.log" 2>&1 & server=$! ;;
  gpu)
    # Requires a dedicated disposable Weston socket, not the desktop compositor.
    [[ ${GENTRIX_WESTON_SOCKET:?supply absolute path to private headless Weston socket} == /*/integrated-gl && -S $GENTRIX_WESTON_SOCKET ]] || exit 1
    export LIBGL_ALWAYS_SOFTWARE=0 RUNE_CPU_FIRST=off RUNE_GPU_LOG=1
    WAYLAND_DISPLAY="$GENTRIX_WESTON_SOCKET" Xwayland "$DISPLAY" -geometry "$geometry" -auth "$XAUTHORITY" -nolisten tcp -noreset >"$out/server.log" 2>&1 & server=$! ;;
  *) echo 'Expected xvfb or gpu' >&2; exit 1 ;;
esac
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
if [[ $GENTRIX_BACKEND == gpu ]]; then glxinfo -B >"$out/gl.txt"; grep 'Accelerated: yes' "$out/gl.txt"; fi
dbus-run-session --config-file="$src/../session.conf" -- python3 "$src/$driver.py" "$out" "$@"
