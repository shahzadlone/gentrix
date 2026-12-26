#!/bin/bash
# bash run.sh MATRIX CONTROL_BIN FRESH_DIRECTORY 821|822|823|824 desk|gate|native|still|layout|direct [names...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?staged matrix}")
release=$build/release
if [[ ! -d $release ]]; then release=$build/packed; fi
[[ -d $release && -x $build/owner ]]
controls=$(realpath "${2:?effects control bin directory}")
prefix=$(realpath "${ACCESS_PREFIX:?Fcitx usr prefix}")
seat=${4:?private display}
arm=${5:?experiment arm}
[[ $seat =~ ^82[1-4]$ && ! -e /tmp/.X11-unix/X$seat && ! -e /tmp/.X$seat-lock ]]
[[ $arm =~ ^(desk|gate|native|still|layout|direct)$ ]]
mkdir "${3:?new private directory}"
out=$(realpath "$3")
shift 5
mkdir "$out"/{home,records}
cd "$out/home"
base=(env -i "HOME=$PWD" "DISPLAY=:$seat" "XAUTHORITY=$out/auth" "GENTRIX_PRIVATE_DISPLAY=:$seat"
    "PATH=$prefix/bin:$PATH" "LD_LIBRARY_PATH=$prefix/lib:${LD_LIBRARY_PATH:-}" "PYTHONPATH=${PYTHONPATH:-}"
    PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory
    XDG_SESSION_TYPE=x11 GENTRIX_BACKEND=xvfb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1
    "TCL_LIBRARY=${TCL_LIBRARY:-}" "TK_LIBRARY=${TK_LIBRARY:?}" WINIT_X11_SCALE_FACTOR=1
    QT_QPA_PLATFORM=xcb QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only
    LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 "VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}"
    "TRIAL_OWNER=$build/owner" "TRIAL_ELECTRON=${TRIAL_ELECTRON:?}" "ACCESS_PREFIX=$prefix")
touch "$out/auth"
"${base[@]}" xauth add ":$seat" . "$(mcookie)"
"${base[@]}" Xvfb ":$seat" -screen 0 1344x900x24 -nolisten tcp -noreset -auth "$out/auth" > "$out/display.log" 2>&1 & server=$!
cleanup() {
    kill "$server" 2>/dev/null || :
    wait "$server" || :
    rm -rf -- "$out/home" "$out/auth"
}
trap cleanup EXIT
"${base[@]}" timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
kill -0 "$server"
if [[ $arm == layout || $arm == direct ]]; then
    base+=(QT_IM_MODULE=compose GTK_IM_MODULE=gtk-im-context-simple XMODIFIERS=@im=none)
else
    base+=(QT_IM_MODULE=fcitx GTK_IM_MODULE=fcitx XMODIFIERS=@im=fcitx "QT_PLUGIN_PATH=$prefix/lib/qt6/plugins"
        "GTK_PATH=$prefix/lib/gtk-4.0" "FCITX_ADDON_DIRS=$prefix/lib/fcitx5" "XDG_DATA_DIRS=$prefix/share:/usr/share")
fi
sample() (
    mkdir "$1"; cd "$1"
    printf 'pcm.null { type null }\npcm.!default { type null }\n' > alsa.conf
    mkdir -p .config/speech-dispatcher/modules speechlog modules
    # Speech Dispatcher also tries to start its two fallback modules. Keep audio on null.
    ln -s /usr/lib/speech-dispatcher/speech-dispatcher-modules/sd_{generic,dummy,espeak-ng} modules/
    cat > .config/speech-dispatcher/speechd.conf <<'END'
DisableAutoSpawn
AudioOutputMethod "alsa"
AudioALSADevice "null"
AddModule "counter" "sd_generic" "counter.conf"
DefaultModule counter
END
    cat > .config/speech-dispatcher/modules/counter.conf <<END
GenericExecuteSynth "printf %s \'\$DATA\' > /dev/null; printf x >> $PWD/dispatches"
GenericLanguage "en" "en-us"
GenericDefaultCharset "utf-8"
AddVoice "en" "MALE1" "counter"
DefaultVoice "counter"
END
    "${base[@]}" setxkbmap -layout us -variant '' -option ''
    "${base[@]}" "HOME=$PWD" "XDG_RUNTIME_DIR=$PWD" "TMPDIR=$PWD" "DBUS_SYSTEM_BUS_ADDRESS=unix:path=$PWD/no-system" \
        "PULSE_SERVER=unix:$PWD/no-pulse" PIPEWIRE_REMOTE=no-pipewire "ALSA_CONFIG_PATH=$PWD/alsa.conf" \
        "SPEECHD_ADDRESS=unix_socket:$PWD/speech.sock" SPEECHD_CMD=/bin/false "BRLAPI_HOST=:$seat" \
        dbus-run-session --config-file="$here/../../session.conf" -- \
        python3 "$here/probe.py" "$release" "$controls" "$out/records" "$arm" "$1" > "$out/$1.log" 2>&1 || {
            for file in client.log speechlog reader.log; do
                if [[ -e $file ]]; then cp -R "$file" "$out/"; fi
            done
            exit 1
        }
)
if (($# == 0)); then
    set -- egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk
fi
for app; do
    [[ $app =~ ^[a-z]+$ && -d $release/$app && ! -e $out/records/$app.json ]]
    if [[ $arm != desk && $arm != gate ]]; then [[ -x $controls/$app ]]; fi
    echo "$seat $arm $app"
    sample "$app"
done
