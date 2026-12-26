#!/bin/bash
# usage: native.sh controls-root keyboard-build gpui-study atk-lib new-root [clients...]
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
base=$(realpath "${1:?native controls}")
keys=$(realpath "${2:?keyboard variants}")
gp=$(realpath "${3:?gpui study}")
export GENTRIX_ATK_BRIDGE=$(realpath "${4:?ATK library directory}")
mkdir -p "${5:?output}/build/release"
out=$(realpath "$5")
shift 5
if (( ! $# )); then set -- egui gpui qt quick rune iced slint floem vizia dioxus freya electron gtk tk swing imgui; fi
for name; do
    case $name in
        gpui) from=$gp/adapter;;
        egui) from=$gp/followup;;
        slint|vizia|dioxus|swing) from=$keys;;
        *) from=$base;;
    esac
    [[ -x $from/release/$name/run ]]
    ln -s "$from/release/$name" "$out/build/release/"
    # Keep the AT-SPI bus independent even when a toolkit cannot expose an action.
    if ! GENTRIX_LIVE_DISPLAY=754 LIVE_PATH=gpu bash "$here/../../composition/live/run.sh" \
        "$out/build" "$out/$name" --release-order "$name" >"$out/$name.log" 2>&1; then
        echo "Unscored: $name"; tail -7 "$out/$name.log"
    else
        tail -1 "$out/$name.log"
    fi
done
