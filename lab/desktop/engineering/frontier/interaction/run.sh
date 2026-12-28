#!/bin/bash
# bash run.sh WORKBENCH_BUILD SHORT_SCRATCH NEW_OUTPUT
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
bin=$(realpath "${1:?workbench build}")
work=$(mktemp -d "$(realpath "${2:?short scratch}")/it.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir "${3:?new output}" "$3/images"
out=$(realpath "$3")
vt=$(realpath "${GHOSTTY_PREFIX:?staged usr}")
im=$(realpath "${ACCESS_PREFIX:?Fcitx usr}")
kit=$(realpath "${DEFRA_KIT:?verified DefraDB kit}")
lib=$(realpath "$(dirname "$(command -v weston)")/../lib")
cd "$work"
mkdir -p .config/speech-dispatcher/modules speechlog modules
ln -s /usr/lib/speech-dispatcher/speech-dispatcher-modules/sd_generic modules/
printf 'pcm.null { type null }\npcm.!default { type null }\n' > alsa.conf
cat > .config/speech-dispatcher/speechd.conf <<'END'
DisableAutoSpawn
AudioOutputMethod "alsa"
AudioALSADevice "null"
AddModule "recorder" "sd_generic" "recorder.conf"
DefaultModule recorder
END
cat > .config/speech-dispatcher/modules/recorder.conf <<'END'
GenericExecuteSynth "echo \'$DATA\' >> $HOME/dispatches"
GenericLanguage "en" "en-us"
GenericDefaultCharset "utf-8"
AddVoice "en" "MALE1" "recorder"
DefaultVoice "recorder"
END
env -i HOME="$work" TMPDIR="$work" XDG_RUNTIME_DIR="$work" LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 \
    PATH="$im/bin:$vt/bin:$PATH" LD_LIBRARY_PATH="$kit:$vt/lib:$lib/weston:$im/lib" \
    PYTHONPATH="$kit/wheels:$vt/lib/python3.14/site-packages:/usr/lib/python3.14/site-packages" PYTHONDONTWRITEBYTECODE=1 \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$work/no-system" PULSE_SERVER="unix:$work/no-pulse" PIPEWIRE_REMOTE=no-pipewire \
    SPEECHD_ADDRESS="unix_socket:$work/speech.sock" SPEECHD_CMD=/bin/false ALSA_CONFIG_PATH="$work/alsa.conf" \
    GSETTINGS_BACKEND=memory QT_SCALE_FACTOR=1 ACCESS_PREFIX="$im" \
    WESTON_MODULE_MAP="headless-backend.so=$lib/libweston-15/headless-backend.so;gl-renderer.so=$lib/libweston-15/gl-renderer.so;kiosk-shell.so=$lib/weston/kiosk-shell.so" \
    dbus-run-session --config-file="$here/../../../session.conf" -- python3 -Bu "$here/probe.py" "$bin" "$out"
