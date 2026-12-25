#!/bin/bash
# After the matrix release build and SDK replay, with integrated lab tools and java on PATH:
# bash run.sh "$matrix_build" "$new_output"; publish only $new_output/results.json.
# For a separately numbered diagnostic pass: bash run.sh "$matrix_build" "$output" client [client ...]
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
root=$(realpath "${1:?matrix build root}")
if (( $# == 2 )); then mkdir "$2"; fi
out=$(realpath "${2:?output directory}")
shift 2
export PYTHONDONTWRITEBYTECODE=1
: "${TRIAL_ELECTRON:?}" "${HISTORY_LAVAPIPE:?}"
command -v java >/dev/null

trial() (
    screen=$1 client=$2 pass=$3
    d=$out/$client-$pass
    mkdir "$d"
    if [[ -e /tmp/.X11-unix/X$screen || -e /tmp/.X$screen-lock ]]; then
        echo ":$screen occupied" >&2
        exit 1
    fi
    unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS SESSION_MANAGER
    home=$(mktemp -d)
    trap 'if [[ -n ${server:-} ]]; then kill "$server" 2>/dev/null || :; wait "$server" || :; fi; rm -rf -- "$home"' EXIT
    export DISPLAY=:$screen XAUTHORITY=$home/auth
    touch "$XAUTHORITY"
    xauth add "$DISPLAY" . "$(mcookie)"
    Xvfb "$DISPLAY" -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset >"$d/server.log" 2>&1 & server=$!
    timeout 8 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
    env -i HOME="$home" XDG_RUNTIME_DIR="$home" XDG_SESSION_TYPE=x11 \
        DISPLAY="$DISPLAY" GENTRIX_PRIVATE_DISPLAY="$DISPLAY" XAUTHORITY="$XAUTHORITY" \
        PATH="$PATH" LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" PYTHONPATH="${PYTHONPATH:-}" \
        TCL_LIBRARY="${TCL_LIBRARY:-}" TK_LIBRARY="${TK_LIBRARY:-}" \
        LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONDONTWRITEBYTECODE=1 GSETTINGS_BACKEND=memory \
        GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1 QT_QPA_PLATFORM=xcb \
        RUNE_UNIX_BACKEND=x11 RUNE_CPU_FIRST=only LIBGL_ALWAYS_SOFTWARE=1 VK_DRIVER_FILES="$HISTORY_LAVAPIPE" \
        TRIAL_ELECTRON="$TRIAL_ELECTRON" TRIAL_OWNER="$root/owner" GENTRIX_BACKEND=xvfb \
        GENTRIX_CHAT="$root/chat/dist" GENTRIX_SDK="$root/sdk/bundle" \
        dbus-run-session --config-file="$here/../../session.conf" -- \
        python3 "$here/exercise.py" "$root/release" "$d" "$client" "$pass"
)

group() {
    screen=$1; shift
    for pass in 1 2; do
        for client; do
            trial "$screen" "$client" "$pass"
        done
    done
}

if (( $# )); then
    (( $# <= 4 ))
    workers=()
    for client; do
        [[ $client =~ ^[a-z]+$ && -f "$out/$client-2/row.json" ]]
        pass=3
        if [[ -f "$out/$client-3/row.json" ]]; then pass=4; fi
        trial "$((760 + ${#workers[@]}))" "$client" "$pass" & workers+=("$!")
    done
else
    group 760 egui dioxus rune swing & a=$!
    group 761 iced freya electron imgui & b=$!
    group 762 slint floem qt tk & c=$!
    group 763 gpui vizia gtk & d=$!
    workers=("$a" "$b" "$c" "$d")
fi
status=0
for worker in "${workers[@]}"; do wait "$worker" || status=1; done
python3 "$here/collect.py" "$out"
exit "$status"
