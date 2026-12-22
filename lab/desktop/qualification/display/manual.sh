#!/bin/bash
# Only on an opt-in, dedicated physical lab session. Never sends compositor
# commands, connects virtual devices or records the desktop.
set -euo pipefail
umask 077
ulimit -c 0
if [[ $# != 3 || $1 != --physical-lab || $2 != /* || ! -S $2 || ! $3 =~ ^(qt|electron|rune)$ ]]; then
    echo 'Usage: manual.sh --physical-lab /absolute/disposable/wayland-socket qt|electron|rune' >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
lab=$(realpath "$here/../..")
rt=$(mktemp -d)
trap 'rm -rf -- "$rt"' EXIT
env -i PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="$lab/integrated:${PYTHONPATH:-}" \
    TRIAL_OWNER="${TRIAL_OWNER:?}" TRIAL_QT="${TRIAL_QT:?}" TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" \
    TRIAL_RUNE="${TRIAL_RUNE:?}" TRIAL_CEF="${TRIAL_CEF:?}" PYTHONDONTWRITEBYTECODE=1 \
    HOME="$rt" XDG_RUNTIME_DIR="$rt" TMPDIR="$rt" XDG_SESSION_TYPE=wayland GSETTINGS_BACKEND=memory \
    WAYLAND_DISPLAY="$2" DBUS_SYSTEM_BUS_ADDRESS="unix:path=$rt/no-system-bus" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    dbus-run-session --config-file="$lab/session.conf" -- python3 "$here/manual.py" "$3"
