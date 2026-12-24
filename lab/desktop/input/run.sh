#!/bin/bash
# Pass a fresh output directory; never reuse a login session, display or bus.
set -euo pipefail
umask 077
out=${1:?usage: bash run.sh NEW_OUTPUT_DIRECTORY}
mkdir "$out"
out=$(realpath "$out")
lab=$(cd "$(dirname "$0")/.." && pwd)
export XDG_RUNTIME_DIR=$(mktemp -d)
export HOME=$XDG_RUNTIME_DIR XAUTHORITY=$XDG_RUNTIME_DIR/auth INPUT_SCREEN=:190
shift
if [[ $# == 0 ]]; then set -- gtk qt electron rune; fi
if [[ "$*" == gpui ]]; then INPUT_SCREEN=:180; fi
export XDG_SESSION_TYPE=x11 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONDONTWRITEBYTECODE=1 GSETTINGS_BACKEND=memory
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
  XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS GDK_SCALE GDK_DPI_SCALE \
  QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS QT_AUTO_SCREEN_SCALE_FACTOR QTWEBENGINE_CHROMIUM_FLAGS
trap 'rm -rf -- "$XDG_RUNTIME_DIR"' EXIT
if [[ -e /tmp/.X11-unix/X${INPUT_SCREEN#:} || -e /tmp/.X${INPUT_SCREEN#:}-lock ]]; then
  echo "Display $INPUT_SCREEN in use; refusing to run." >&2
  exit 1
fi
python3 - <<'PY'
import os, socket, struct
with open(os.environ['XAUTHORITY'], 'xb') as auth:
    auth.write(struct.pack('>H', 256))  # FamilyLocal
    number = os.environ['INPUT_SCREEN'][1:].encode()
    for value in (socket.gethostname().encode(), number, b'MIT-MAGIC-COOKIE-1', os.urandom(16)):
        auth.write(struct.pack('>H', len(value)) + value)
PY
dbus-run-session --config-file="$lab/session.conf" -- python3 "$lab/input/probe.py" "$@"
cp "$XDG_RUNTIME_DIR"/{results.json,*.png} "$out/"
