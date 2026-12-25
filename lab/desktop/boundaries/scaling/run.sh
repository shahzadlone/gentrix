#!/bin/bash
# Usage: bash run.sh EXTRACTED_RELEASE NEW_PRIVATE_DIR [client ...]
set -euo pipefail
umask 077
ulimit -c 0
src=$(realpath "$(dirname "$0")")
release=$(realpath "${1:?extracted release}")
mkdir "${2:?new private output directory}"
out=$(realpath "$2")
shift 2
: "${TRIAL_ELECTRON:?native Electron binary}"
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET SWAYSOCK I3SOCK WAYLAND_DEBUG \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME DBUS_SESSION_BUS_ADDRESS \
    AT_SPI_BUS_ADDRESS SESSION_MANAGER XMODIFIERS GDK_SCALE GDK_DPI_SCALE QT_SCALE_FACTOR \
    QT_SCREEN_SCALE_FACTORS QT_AUTO_SCREEN_SCALE_FACTOR WINIT_X11_SCALE_FACTOR WINIT_UNIX_BACKEND \
    VK_DRIVER_FILES TRIAL_TEXTURE GENTRIX_WESTON_SOCKET ELECTRON_OZONE_PLATFORM_HINT SLINT_BACKEND
export HOME=$out/home XDG_RUNTIME_DIR=$out/seat SCALING_SEAT=$out/seat XAUTHORITY=$out/auth
mkdir "$HOME" "$XDG_RUNTIME_DIR"
trap 'rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$XAUTHORITY"' EXIT
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONDONTWRITEBYTECODE=1 GSETTINGS_BACKEND=memory
export LIBGL_ALWAYS_SOFTWARE=0 RUNE_CPU_FIRST=off
export WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=2 WLR_RENDERER=gles2
export WLR_RENDER_DRM_DEVICE=${WLR_RENDER_DRM_DEVICE:-/dev/dri/renderD128}
[[ ! -e /tmp/.X11-unix/X766 && ! -e /tmp/.X766-lock ]]
touch "$XAUTHORITY"
xauth add :766 . "$(mcookie)"
cat >"$out/sway.conf" <<'EOF'
xwayland disable
swaybg_command -
default_border none
default_floating_border none
focus_follows_mouse no
mouse_warping none
output HEADLESS-1 mode 1344x900 scale 1 position 0 0
output HEADLESS-2 mode 2688x1800 scale 2 position 1344 0
EOF
xml=${WLR_PROTOCOLS_DIR:-/usr/share/wlr-protocols}/unstable/wlr-virtual-pointer-unstable-v1.xml
wayland-scanner client-header "$xml" "$out/pointer.h"
wayland-scanner private-code "$xml" "$out/protocol.c"
cc -I"$out" "$src/pointer.c" "$out/protocol.c" -lwayland-client -o "$out/pointer"
dbus-run-session --config-file="$src/../../session.conf" -- python3 "$src/measure.py" "$release" "$out" "$@"
