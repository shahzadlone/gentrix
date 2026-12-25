#!/bin/bash
# bash run.sh COMPOSE_BIN_DIR NEW_PRIVATE_OUTPUT [CLIENT ...]
# Publish only results.json. Each sample gets a new X server, home and bus.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
lab=$(realpath "$here/../..")
bin=$(realpath "${1:?compose bin directory}")
mkdir "${2:?new output directory}"
out=$(realpath "$2")
shift 2
if [[ $# == 0 ]]; then
    set -- egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk
fi

sample() (
    if [[ -e /tmp/.X11-unix/X746 || -e /tmp/.X746-lock ]]; then
        echo 'Display :746 occupied' >&2; exit 1
    fi
    home=$(mktemp -d /tmp/gentrix-reader.XXXXXXXX)
    trap 'rm -rf -- "$home"' EXIT
    cd "$home"
    export XAUTHORITY=$home/auth
    touch auth
    xauth add :746 . "$(mcookie)"
    printf 'pcm.null { type null }\npcm.!default { type null }\n' > alsa.conf
    # Qualification's private dispatcher, but count deliveries instead of synthesizing
    # audio. Explicit module directory excludes the automatic TTS fallbacks.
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
        XAUTHORITY="$XAUTHORITY" INPUT_SCREEN=:746 GENTRIX_BACKEND=xvfb \
        DBUS_SYSTEM_BUS_ADDRESS="unix:path=$home/no-system" PULSE_SERVER="unix:$home/no-pulse" \
        PIPEWIRE_REMOTE=no-pipewire ALSA_CONFIG_PATH="$home/alsa.conf" \
        SPEECHD_ADDRESS="unix_socket:$home/speech.sock" SPEECHD_CMD=/bin/false BRLAPI_HOST=:746 \
        PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" \
        PYTHONPATH="$lab/integrated:$lab:${PYTHONPATH:-}" PYTHONDONTWRITEBYTECODE=1 \
        TCL_LIBRARY="${TCL_LIBRARY:-}" TK_LIBRARY="${TK_LIBRARY:-}" \
        LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory \
        GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1 QT_QPA_PLATFORM=xcb \
        RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only LIBGL_ALWAYS_SOFTWARE=1 \
        VK_DRIVER_FILES="${HISTORY_LAVAPIPE:?}" TRIAL_ELECTRON="${TRIAL_ELECTRON:?}" \
        dbus-run-session --config-file="$lab/session.conf" -- python3 "$here/study.py" "$bin/$1" \
        > session.log 2>&1 || {
            mkdir "$out/$1-failure"
            cp -R session.log speechlog "$out/$1-failure/"
            if [[ -f reader.log ]]; then cp reader.log "$out/$1-failure/"; fi
            exit 1
        }
    cp sample.json "$out/$1.json"
)

for client; do
    [[ $client =~ ^[a-z]+$ && -x $bin/$client && ! -e $out/$client.json ]] || exit 2
    echo "Orca: $client"
    sample "$client"
done
jq -s add "$out"/*.json > "$out/results.json"
