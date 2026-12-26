#!/bin/bash
# bash run.sh ENGINEERING_BUILD KEEPER NEW_PRIVATE_DIRECTORY 872..875 [clients...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?engineering build}")
keeper=$(realpath "${2:?keeper binary}")
seat=${4:?private seat}
prefix=$(realpath "${ACCESS_PREFIX:?Fcitx usr prefix}")
[[ -x $keeper && -d $build/release && $seat =~ ^87[2-5]$ ]]
[[ ! -e /tmp/.X11-unix/X$seat && ! -e /tmp/.X$seat-lock ]]
mkdir "${3:?new directory}"
out=$(realpath "$3")
shift 4
mkdir "$out"/{home,records}
cd "$out/home"
base=(env -i "HOME=$PWD" "DISPLAY=:$seat" "GENTRIX_PRIVATE_DISPLAY=:$seat" "XAUTHORITY=$out/auth"
    "PATH=$prefix/bin:$PATH" "LD_LIBRARY_PATH=$prefix/lib:${LD_LIBRARY_PATH:-}" "PYTHONPATH=${PYTHONPATH:-}"
    PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory
    XDG_SESSION_TYPE=x11 GENTRIX_BACKEND=xvfb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1
    "TCL_LIBRARY=${TCL_LIBRARY:-}" "TK_LIBRARY=${TK_LIBRARY:?}" WINIT_X11_SCALE_FACTOR=1
    QT_QPA_PLATFORM=xcb QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only
    LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 "VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}"
    "TRIAL_ELECTRON=${TRIAL_ELECTRON:?}" "ACCESS_PREFIX=$prefix"
    QT_IM_MODULE=fcitx GTK_IM_MODULE=fcitx XMODIFIERS=@im=fcitx "QT_PLUGIN_PATH=$prefix/lib/qt6/plugins"
    "GTK_PATH=$prefix/lib/gtk-4.0" "FCITX_ADDON_DIRS=$prefix/lib/fcitx5" "XDG_DATA_DIRS=$prefix/share:/usr/share")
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
sample() (
    mkdir "$1"; cd "$1"
    printf 'pcm.null { type null }\npcm.!default { type null }\n' > alsa.conf
    mkdir -p .config/speech-dispatcher/modules speechlog modules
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
        python3 "$here/journey.py" "$build" "$keeper" "$out/records" "$1" > "$out/$1.log" 2>&1
)
if (($# == 0)); then
    set -- egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk quick
fi
for app; do
    [[ $app =~ ^[a-z]+$ && -d $build/release/$app && ! -e $out/records/$app.json ]]
    echo "$seat $app"
    sample "$app"
done
