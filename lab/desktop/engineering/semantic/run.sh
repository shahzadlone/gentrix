#!/bin/bash
# bash run.sh STAGING_ROOT KEEPER NEW_SHORT_DIRECTORY 883|884 [clients...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
build=$(realpath "${1:?engineering build}")
keeper=$(realpath "${2:?keeper}")
seat=${4:?seat}
prefix=$(realpath "${ACCESS_PREFIX:?Fcitx usr prefix}")
wm=$(realpath "${JWM:?private JWM executable}")
[[ -x $keeper && -x $wm && -d $build/release && $seat =~ ^88[34]$ ]]
[[ ! -e /tmp/.X11-unix/X$seat && ! -e /tmp/.X$seat-lock ]]
mkdir "${3:?new private directory}"
out=$(realpath "$3")
shift 4
mkdir "$out"/{home,records}
cd "$out/home"
base=(env -i "HOME=$PWD" "DISPLAY=:$seat" "GENTRIX_PRIVATE_DISPLAY=:$seat" "XAUTHORITY=$out/auth"
    "PATH=$prefix/bin:$PATH" "LD_LIBRARY_PATH=$prefix/lib:${LD_LIBRARY_PATH:-}" "PYTHONPATH=${PYTHONPATH:-}"
    PYTHONDONTWRITEBYTECODE=1 LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory
    XDG_SESSION_TYPE=x11 GENTRIX_BACKEND=xvfb GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1
    "TCL_LIBRARY=${TCL_LIBRARY:?}" "TK_LIBRARY=${TK_LIBRARY:?}" WINIT_X11_SCALE_FACTOR=1
    QT_QPA_PLATFORM=xcb QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1 RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only
    LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 "VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}"
    "TRIAL_ELECTRON=${TRIAL_ELECTRON:?}" "ACCESS_PREFIX=$prefix" "JWM=$wm"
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
    set -e
    mkdir "$1"; cd "$1"
    printf 'pcm.null { type null }\npcm.!default { type null }\n' > alsa.conf
    mkdir -p .config/speech-dispatcher/modules speechlog modules
    ln -s /usr/lib/speech-dispatcher/speech-dispatcher-modules/sd_{generic,dummy,espeak-ng} modules/
    cat > .config/speech-dispatcher/speechd.conf <<'END'
DisableAutoSpawn
AudioOutputMethod "alsa"
AudioALSADevice "null"
AddModule "recorder" "sd_generic" "recorder.conf"
DefaultModule recorder
END
    cat > .config/speech-dispatcher/modules/recorder.conf <<'END'
GenericExecuteSynth "printf '%s\\n' \'$DATA\' >> $HOME/dispatches"
GenericLanguage "en" "en-us"
GenericDefaultCharset "utf-8"
AddVoice "en" "MALE1" "recorder"
DefaultVoice "recorder"
END
    # The normal-window selector also covers clients without WM_CLASS.
    selector='<Class>.*</Class>'
    if [[ ${JWM_MATCH:-class} == normal ]]; then selector='<Type>normal</Type>'; fi
    focus=''
    if [[ ${JWM_ON_CLICK:-0} == 1 ]]; then focus='<Group><Class>.*</Class><Option>nofocus</Option></Group>'; fi
    # In the stage-only contrast leave “Terminal companion” on normal map focus.
    if [[ ${JWM_ON_CLICK:-0} == stage ]]; then focus='<Group><Title>^([^T].*|)$</Title><Option>nofocus</Option></Group>'; fi
    printf '<JWM><FocusModel>click</FocusModel><Group>%s<Option>noborder</Option><Option>notitle</Option></Group>%s</JWM>\n' "$selector" "$focus" > .jwmrc
    "${base[@]}" setxkbmap -layout us -variant '' -option ''
    "${base[@]}" "HOME=$PWD" "XDG_RUNTIME_DIR=$PWD" "TMPDIR=$PWD" "DBUS_SYSTEM_BUS_ADDRESS=unix:path=$PWD/no-system" \
        "PULSE_SERVER=unix:$PWD/no-pulse" PIPEWIRE_REMOTE=no-pipewire "ALSA_CONFIG_PATH=$PWD/alsa.conf" \
        "SPEECHD_ADDRESS=unix_socket:$PWD/speech.sock" SPEECHD_CMD=/bin/false "BRLAPI_HOST=:$seat" \
        "SEMANTIC_ADMIT=${SEMANTIC_ADMIT:-0}" "SEMANTIC_SLOW=${SEMANTIC_SLOW:-0}" \
        "SEMANTIC_ARM=${SEMANTIC_ARM:-original}" \
        dbus-run-session --config-file="$here/../../session.conf" -- \
        python3 "$here/drive.py" "$build" "$keeper" "$out/records" "$1" > "$out/$1.log" 2>&1
    grep -E 'KP_Up|KP_Home|KP_8|SPEECH OUTPUT:' reader.log > "$out/$1.reader" || :
    if [[ ${SEMANTIC_ARM:-original} == preview ]]; then
        awk '/AXText: Line at offset .*cedar(A|好)42x/{p=1} p{print} p && /_generate_text_line:/{p=0}' reader.log > "$out/$1.trace"
    fi
)
if (($# == 0)); then
    set -- egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron
fi
for app; do
    [[ $app =~ ^[a-z]+$ && -d $build/release/$app && ! -e $out/records/$app.json ]]
    echo "$seat $app"
    set +e
    sample "$app"
    code=$?
    set -e
    if ((code)); then
        echo "$code" > "$out/records/$app.failed"
        echo "failed: $app ($code)" >&2
    fi
done
