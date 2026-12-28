#!/usr/bin/env bash
# From the repo root: run.sh WORKBENCH_BUILD PINNED_GENTS SHORT_SCRATCH NEW_OUTPUT
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
bin=$(realpath "${1:?workbench build}")
gents=$(realpath "${2:?rc8 CLI}")
work=$(mktemp -d "$(realpath "${3:?short scratch}")/co.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir "${4:?new output}" "$4/images"
out=$(realpath "$4")
vt=$(realpath "${GHOSTTY_PREFIX:?staged usr}")
kit=$(realpath "${DEFRA_KIT:?DefraDB kit}")
lib=$(realpath "$(dirname "$(command -v weston)")/../lib")
src="$here/../../../../workbench"
cd "$work"
patch --fuzz=0 -o window.cpp "$src/window.cpp" <"$here/window.patch"
c++ -std=c++17 -O1 -fPIC -Wall -Wextra -I"$src" -I"$here" window.cpp \
    $(pkg-config --cflags --libs Qt6Widgets Qt6Network) -o guest-window
unshare -Ucn --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
' isolated env -i HOME="$work" XDG_RUNTIME_DIR="$work" TMPDIR="$work" LANG=C.UTF-8 \
    PATH="$vt/bin:$PATH" LD_LIBRARY_PATH="$kit:$vt/lib:$lib/weston" \
    PYTHONPATH="$vt/lib/python3.14/site-packages" PYTHONDONTWRITEBYTECODE=1 \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$work/no-system" GSETTINGS_BACKEND=memory \
    QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 LIBGL_ALWAYS_SOFTWARE=1 \
    WESTON_MODULE_MAP="x11-backend.so=$lib/libweston-15/x11-backend.so;kiosk-shell.so=$lib/weston/kiosk-shell.so;gl-renderer.so=$lib/libweston-15/gl-renderer.so" \
    dbus-run-session --config-file="$here/../../../session.conf" -- \
    python3 -Bu "$here/trial.py" "$bin" "$gents" "$work" "$out"
