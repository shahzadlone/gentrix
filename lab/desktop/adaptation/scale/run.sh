#!/bin/bash
# Usage: bash run.sh EXTRACTED_RELEASE NEW_PRIVATE_OUTPUT [candidate ...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
release=$(realpath "${1:?matrix release directory}")
mkdir "${2:?new private output}"
out=$(realpath "$2")
shift 2
scratch=$(mktemp -d /tmp/gx-scale.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
env -i PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="${PYTHONPATH:-}" \
    TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" TK_LIBRARY="${TK_LIBRARY:?}" \
    HOME="$scratch" TMPDIR="$scratch" XDG_RUNTIME_DIR="$scratch" LANG=C.UTF-8 \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$scratch/no-system-bus" GSETTINGS_BACKEND=memory \
    WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_RENDERER=gles2 \
    GDK_BACKEND=wayland QT_QPA_PLATFORM=wayland RUNE_UNIX_BACKEND=wayland \
    XDG_SESSION_TYPE=wayland PYTHONDONTWRITEBYTECODE=1 \
    dbus-run-session --config-file="$here/../../session.conf" -- \
    python3 "$here/probe.py" "$release" "$out" "$@"
python3 -B "$here/collect.py" "$out"
