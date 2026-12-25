#!/bin/bash
# bash run.sh MATRIX NEW_OUTPUT forward|reverse|native|delay|immediate|handoff|defer-left|defer-right [names...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?matrix staging directory}")
mkdir "${2:?new private directory}"
out=$(realpath "$2")
shift 2
root=$(realpath "${ACCESS_PREFIX:?extracted Fcitx usr}")
case $1 in
    forward|immediate|handoff|defer-right) screen=781;;
    reverse|native|delay|defer-left) screen=782;;
    *) exit 2;;
esac
[[ ! -e /tmp/.X11-unix/X$screen && ! -e /tmp/.X$screen-lock ]]
mkdir "$out/home" "$out/seat"
export XAUTHORITY=$out/auth DISPLAY=:$screen
cd "$out/home"
export HOME=$PWD TMPDIR=$PWD XDG_RUNTIME_DIR=$out/seat
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
Xvfb "$DISPLAY" -screen 0 1344x900x24 -nolisten tcp -noreset -auth "$XAUTHORITY" >"$out/display.log" 2>&1 & server=$!
cleanup() {
    kill "$server" 2>/dev/null || :
    wait "$server" || :
    rm -rf -- "$out/home" "$out/seat" "$XAUTHORITY"
}
trap cleanup EXIT
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
kill -0 "$server"
if [[ $1 == native || $1 == delay ]]; then
    src=$here/../../effects/controls
    mkdir classes
    javac -encoding UTF-8 -d classes "$src/Compose.java"
    g++ -std=c++20 -fPIC -O2 -o qt "$src/qt.cpp" $(pkg-config --cflags --libs Qt6Widgets)
    launcher() { local bin=$1; shift; { printf '#!/bin/bash\nexec'; printf ' %q' "$@"; printf '\n'; } > "$bin"; chmod +x "$bin"; }
    launcher electron "$TRIAL_ELECTRON" --ozone-platform=x11 --force-renderer-accessibility "$src/electron/main.cjs"
    for app in gtk tk; do launcher "$app" python3 "$src/${app}_compose.py"; done
    launcher swing java -Dsun.java2d.uiScale=1 -cp "$PWD/classes" Compose
fi
env -i HOME="$HOME" TMPDIR="$HOME" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" XDG_SESSION_TYPE=x11 \
    DISPLAY="$DISPLAY" XAUTHORITY="$XAUTHORITY" GENTRIX_PRIVATE_DISPLAY="$DISPLAY" GENTRIX_BACKEND=xvfb \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$HOME/no-system" PATH="$root/bin:$PATH" LD_LIBRARY_PATH="$root/lib:${LD_LIBRARY_PATH:-}" \
    PYTHONPATH="${PYTHONPATH:-}" PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory \
    TCL_LIBRARY="${TCL_LIBRARY:-}" TK_LIBRARY="${TK_LIBRARY:-}" \
    GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1 QT_QPA_PLATFORM=xcb \
    RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 \
    VK_DRIVER_FILES="${HISTORY_LAVAPIPE:?}" TRIAL_OWNER="$build/owner" TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" \
    ACCESS_PREFIX="$root" QT_PLUGIN_PATH="$root/lib/qt6/plugins" QT_IM_MODULE=fcitx GTK_IM_MODULE=fcitx \
    GTK_PATH="$root/lib/gtk-4.0" FCITX_ADDON_DIRS="$root/lib/fcitx5" XDG_DATA_DIRS="$root/share:/usr/share" XMODIFIERS=@im=fcitx \
    dbus-run-session --config-file="$here/../../session.conf" -- python3 "$here/probe.py" "$build/release" "$out" "$@"
