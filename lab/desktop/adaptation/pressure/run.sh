#!/bin/bash
# bash run.sh MATRIX_BUILD NEW_OUTPUT_DIR [client ...]
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
desk=$(dirname "$(dirname "$src")")
build=$(realpath "${1:?matrix build directory}")
mkdir "${2:?new output directory}"
out=$(realpath "$2")
shift 2
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR VK_DRIVER_FILES TRIAL_TEXTURE CODEX_HOME GENTRIX_WESTON_SOCKET WAYLAND_DEBUG LD_PRELOAD
export XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory PYTHONDONTWRITEBYTECODE=1
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 LIBGL_ALWAYS_SOFTWARE=0
export GENTRIX_BACKEND=gpu RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=off
export QT_QPA_PLATFORM=xcb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1
export XDG_RUNTIME_DIR=$out/seat HOME=$out/home XAUTHORITY=$out/auth TMPDIR=$out/tmp
mkdir "$XDG_RUNTIME_DIR" "$HOME" "$TMPDIR"
cleanup() {
    for pid in ${xserver:-} ${weston:-}; do kill "$pid" 2>/dev/null || :; wait "$pid" || :; done
    rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$TMPDIR" "$XAUTHORITY"
}
trap cleanup EXIT
# Same generated GL helpers as assurance/leases. Keep its authenticated
# child, reader loop and composition path; replace only the broker driver.
{
    sed -e '/^struct Packet {/a\    int slot, frame;' \
        -e 's/^static void snapshot(\(.*\), Handles\& handles)/static GLuint source(\1)/' \
        -e '/^    int w = p.pane.width;/,$d' "$desk/effects/texture/relay.cpp"
    printf '    return src;\n}\n'
    sed -n '/^constexpr int slots/,/^static void receive_loop/{ /^static void receive_loop/!p; }; /^static void capture(/,/^}/p' \
        "$desk/resilience/surfaces/pool.cpp"
} >"$out/broker.hpp"
sed '/^static int allocated(/,$d' "$desk/assurance/leases/broker.cpp" >"$out/leases.hpp"
c++ -std=c++17 -O2 -Wall -Wextra -I"$out" "$src/fanout.cpp" -o "$out/fanout" \
    $(pkg-config --cflags --libs epoxy libdrm xcb xcb-composite xcb-dri3)
[[ ! -e /tmp/.X11-unix/X830 && ! -e /tmp/.X830-lock ]]
weston -B headless --renderer=gl --width=1344 --height=900 --no-config --shell=kiosk-shell.so \
    --idle-time=0 -S pressure-gl >"$out/weston.log" 2>&1 & weston=$!
timeout 8 sh -c 'until test -S "$XDG_RUNTIME_DIR/pressure-gl"; do sleep .04; done'
export DISPLAY=:830 GENTRIX_PRIVATE_DISPLAY=:830
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
WAYLAND_DISPLAY=pressure-gl Xwayland "$DISPLAY" -geometry 1344x900 -auth "$XAUTHORITY" \
    -nolisten tcp -noreset -glamor gl >"$out/xwayland.log" 2>&1 & xserver=$!
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
glxinfo -B >"$out/gl.txt"
grep 'Accelerated: yes' "$out/gl.txt"
timeout 240 dbus-run-session --config-file="$desk/session.conf" -- python3 -B "$src/probe.py" \
    "$out" "$build/release" "$@"
