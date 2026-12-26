#!/bin/bash
# Run only under a fresh headless compositor per trial; no existing display reachable.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
release=$(realpath "${1:?unpacked matrix release directory}")
mkdir "${2:?new output directory}"
out=$(realpath "$2")
shift 2
scratch=$(mktemp -d /tmp/gx-cross.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
xml=${WLR_XML:-/usr/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml}
wayland-scanner client-header "$xml" "$scratch/pointer.h"
wayland-scanner private-code "$xml" "$scratch/protocol.c"
cc -O2 -Wall -Werror -I"$scratch" "$here/pointer.c" "$scratch/protocol.c" -o "$out/pointer" $(pkg-config --cflags --libs wayland-client)
env -i HOME="$scratch" XDG_RUNTIME_DIR="$scratch" TMPDIR="$scratch" \
    PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="${PYTHONPATH:-}" \
    LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" TK_LIBRARY="${TK_LIBRARY:?}" \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$scratch/no-system-bus" GSETTINGS_BACKEND=memory \
    WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_RENDERER=gles2 \
    GDK_BACKEND=wayland QT_QPA_PLATFORM=wayland RUNE_UNIX_BACKEND=wayland XDG_SESSION_TYPE=wayland \
    dbus-run-session --config-file="$here/../../session.conf" -- python3 "$here/cross.py" "$release" "$out" "$@"
