#!/bin/bash
set -euo pipefail
[[ $DISPLAY == :198 && ! -e /tmp/.X11-unix/X198 && ! -e /tmp/.X198-lock ]] || exit 1
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset & server=$!
trap 'kill "$server" 2>/dev/null || :; wait "$server" || :' EXIT
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
dbus-run-session --config-file="$1/session.conf" -- python3 "$2/package.py" "$@"
