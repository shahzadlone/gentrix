#!/bin/bash
# Usage: bash run.sh NEW_TEMP_OUTPUT_DIR PROTOCOL_XML_DIR [qt electron rune rune-ozone gpui gtk]
# Supply wlr-virtual-pointer-unstable-v1.xml and virtual-keyboard-unstable-v1.xml.
set -euo pipefail
umask 077
ulimit -c 0
here=$(cd "$(dirname "$0")" && pwd)
lab=$(realpath "$here/../..")
mkdir "${1:?new private output directory}"
out=$(realpath "$1")
xml=$(realpath "${2:?directory containing input protocol XML}")
shift 2
# Chromium appends a singleton socket name to TMPDIR. Keep it short even with nested reports.
rt=$(mktemp -d "${TMPDIR:-/tmp}/d.XXXXXX")
trap 'rm -rf -- "$rt"' EXIT
export TMPDIR=$rt
for kind in keyboard pointer; do
    src=virtual-keyboard-unstable-v1.xml
    if [[ $kind == pointer ]]; then src=wlr-virtual-pointer-unstable-v1.xml; fi
    wayland-scanner client-header "$xml/$src" "$rt/$kind.h"
    wayland-scanner private-code "$xml/$src" "$rt/$kind.c"
done
cc -I"$rt" "$here/seat.c" "$rt"/{pointer,keyboard}.c -o "$rt/seat" $(pkg-config --cflags --libs wayland-client xkbcommon)
# Never inherit desktop sockets, user settings or Chromium flags. No XWayland,
# hardware seats, display devices, service activation or ambient session bus.
env -i PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="$lab/integrated:${PYTHONPATH:-}" \
    TRIAL_OWNER="${TRIAL_OWNER:?}" TRIAL_QT="${TRIAL_QT:-}" TRIAL_ELECTRON="${TRIAL_ELECTRON:-}" \
    TRIAL_GTK="${TRIAL_GTK:-}" TRIAL_GTK_ROOT="${TRIAL_GTK_ROOT:-}" GENTRIX_HANDOFF="${GENTRIX_HANDOFF:-}" \
    ${GDK_DPI_SCALE:+GDK_DPI_SCALE="$GDK_DPI_SCALE"} \
    TRIAL_RUNE="${TRIAL_RUNE:-}" TRIAL_GPUI="${TRIAL_GPUI:-}" TRIAL_CEF="${TRIAL_CEF:?}" PYTHONDONTWRITEBYTECODE=1 \
    HOME="$rt" XDG_RUNTIME_DIR="$rt" TMPDIR="$rt" XDG_SESSION_TYPE=wayland GSETTINGS_BACKEND=memory \
    ${VK_DRIVER_FILES:+VK_DRIVER_FILES="$VK_DRIVER_FILES"} \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$rt/no-system-bus" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=2 WLR_RENDERER=pixman \
    dbus-run-session --config-file="$lab/session.conf" -- python3 "$here/probe.py" "$out" "$@"
