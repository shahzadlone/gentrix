#!/bin/bash
# bash run.sh MATRIX_BUILD NEW_PRIVATE_OUTPUT [CLIENT ...]
# EDITING_JOURNEY=route for an independent, unfiltered reader-key journey.
# EDITING_JOURNEY=guard for the same review with separate command context.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
lab=$(realpath "$here/../..")
build=$(realpath "${1:?matrix build directory}")
# Both layouts occur in the matrix: a separately packed release, or build.sh.
packages=$build/release
sdk=$build/sdk/bundle
if [[ ! -d $packages ]]; then packages=$build/packed; fi
if [[ ! -e $sdk/surface.cjs ]]; then sdk=$build/sdk; fi
[[ -d $packages && -f $sdk/surface.cjs && -x $build/owner && -d $build/chat/dist ]]
mkdir "${2:?new private output directory}"
out=$(realpath "$2")
shift 2
screen=${EDITING_DISPLAY:-764}
journey=${EDITING_JOURNEY:-editor}
[[ $screen =~ ^76[45]$ && ! -e /tmp/.X11-unix/X$screen && ! -e /tmp/.X$screen-lock ]]
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
    XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XMODIFIERS QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
    QT_AUTO_SCREEN_SCALE_FACTOR VK_DRIVER_FILES TRIAL_TEXTURE CODEX_HOME GENTRIX_WESTON_SOCKET
export XDG_RUNTIME_DIR=$out/seat HOME=$out/home XAUTHORITY=$out/auth
export LIBGL_ALWAYS_SOFTWARE=0
lib=$(dirname "$(command -v weston)")/../lib
if [[ -z ${WESTON_MODULE_MAP:-} && -f $lib/libweston-15/headless-backend.so ]]; then
    export WESTON_MODULE_MAP="headless-backend.so=$lib/libweston-15/headless-backend.so;gl-renderer.so=$lib/libweston-15/gl-renderer.so;kiosk-shell.so=$lib/weston/kiosk-shell.so"
fi
mkdir "$XDG_RUNTIME_DIR" "$HOME"
cleanup() {
    for pid in ${xserver:-} ${weston:-}; do kill "$pid" 2>/dev/null || :; wait "$pid" || :; done
    rm -rf -- "$HOME" "$XDG_RUNTIME_DIR" "$XAUTHORITY"
}
trap cleanup EXIT
weston -B headless --renderer=gl --width=1344 --height=900 --no-config --shell=kiosk-shell.so \
    --idle-time=0 -S edit-gl >"$out/weston.log" 2>&1 & weston=$!
timeout 8 sh -c 'until test -S "$XDG_RUNTIME_DIR/edit-gl"; do sleep .04; done'
export DISPLAY=:$screen
touch "$XAUTHORITY"
xauth add "$DISPLAY" . "$(mcookie)"
WAYLAND_DISPLAY=edit-gl Xwayland "$DISPLAY" -geometry 1344x900 -auth "$XAUTHORITY" \
    -nolisten tcp -noreset -glamor gl >"$out/xwayland.log" 2>&1 & xserver=$!
timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
glxinfo -B >"$out/gl.txt"
grep 'Accelerated: yes' "$out/gl.txt"

# As in effects/reader, never contact the real desktop, audio server or Orca.
# Give each candidate a new session, private registry, home and reader process.
sample() (
    home=$(mktemp -d "$HOME/reader.XXXXXXXX")
    cd "$home"
    printf 'pcm.null { type null }\npcm.!default { type null }\n' > alsa.conf
    mkdir -p .config/speech-dispatcher/modules speechlog modules
    ln -s /usr/lib/speech-dispatcher/speech-dispatcher-modules/sd_generic modules/
    cat > .config/speech-dispatcher/speechd.conf <<'END'
DisableAutoSpawn
AudioOutputMethod "alsa"
AudioALSADevice "null"
AddModule "counter" "sd_generic" "counter.conf"
DefaultModule counter
END
    cat > .config/speech-dispatcher/modules/counter.conf <<END
GenericExecuteSynth "printf %s \'\$DATA\' > /dev/null; printf x >> $home/dispatches"
GenericLanguage "en" "en-us"
GenericDefaultCharset "utf-8"
AddVoice "en" "MALE1" "counter"
DefaultVoice "counter"
END
    env -i HOME="$home" XDG_RUNTIME_DIR="$home" TMPDIR="$home" XDG_SESSION_TYPE=x11 \
        XAUTHORITY="$XAUTHORITY" DISPLAY="$DISPLAY" GENTRIX_PRIVATE_DISPLAY="$DISPLAY" GENTRIX_BACKEND=gpu \
        DBUS_SYSTEM_BUS_ADDRESS="unix:path=$home/no-system" PULSE_SERVER="unix:$home/no-pulse" \
        PIPEWIRE_REMOTE=no-pipewire ALSA_CONFIG_PATH="$home/alsa.conf" \
        SPEECHD_ADDRESS="unix_socket:$home/speech.sock" SPEECHD_CMD=/bin/false BRLAPI_HOST="$DISPLAY" \
        PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="${PYTHONPATH:-}" PYTHONDONTWRITEBYTECODE=1 \
        TCL_LIBRARY="${TCL_LIBRARY:-}" TK_LIBRARY="${TK_LIBRARY:-}" \
        LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory \
        GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1 QT_QPA_PLATFORM=xcb \
        QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=off LIBGL_ALWAYS_SOFTWARE=0 \
        TRIAL_OWNER="$build/owner" GENTRIX_CHAT="$build/chat/dist" GENTRIX_SDK="$sdk" \
        TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" \
        dbus-run-session --config-file="$lab/session.conf" -- python3 "$here/measure_editing.py" "$packages" "$out" "$1" "$journey" \
        > "$out/$1.log" 2>&1
)
if (($# == 0)); then
    set -- egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk
fi
mkdir "$out/records"
for client; do
    [[ $client =~ ^[a-z]+$ && -d $packages/$client && ! -e $out/records/$client.json ]] || exit 2
    echo "Workspace: $client"
    sample "$client"
    jq -c '[.client,.stage,.failure,.visual,.replaced,.recipient]' "$out/records/$client.json"
done
jq -s . "$out"/records/*.json > "$out/results.json"
