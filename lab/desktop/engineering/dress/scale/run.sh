#!/bin/bash
# Reuse the selectable surface clients, display driver and private virtual seat.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
lab=$(realpath "$here/../../..")
surface=$(realpath "${1:?surface build directory}")
egui=$(realpath "${2:?Wayland-enabled egui executable}")
mkdir "${3:?new private measurement directory}"
out=$(realpath "$3")
shift 3
rt=$(mktemp -d /tmp/gx-density.XXXXXXXX)
trap 'rm -rf -- "$rt"' EXIT
for kind in keyboard pointer; do
    if [[ $kind == keyboard ]]; then
        xml=${KEYBOARD_XML:?path to virtual-keyboard-unstable-v1.xml}
    else
        xml=${WLR_XML:-/usr/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml}
    fi
    wayland-scanner client-header "$xml" "$rt/$kind.h"
    wayland-scanner private-code "$xml" "$rt/$kind.c"
done
cc -I"$rt" "$lab/qualification/display/seat.c" "$rt/"{keyboard,pointer}.c \
    -o "$rt/seat" $(pkg-config --cflags --libs wayland-client xkbcommon)
env -i PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="${PYTHONPATH:-}" \
    LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 HOME="$rt" XDG_RUNTIME_DIR="$rt" TMPDIR="$rt" \
    WLR_BACKENDS=headless WLR_RENDERER=gles2 WLR_HEADLESS_OUTPUTS=1 QT_QPA_PLATFORM=wayland \
    XDG_SESSION_TYPE=wayland DBUS_SYSTEM_BUS_ADDRESS="unix:path=$rt/no-system-bus" GSETTINGS_BACKEND=memory \
    dbus-run-session --config-file="$lab/session.conf" -- python3 "$here/probe.py" "$surface" "$egui" "$out" "$@"
