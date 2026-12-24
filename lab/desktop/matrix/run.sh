#!/bin/bash
set -euo pipefail
umask 077
m=$(realpath "$(dirname "$0")")
t=$(realpath "${1:?pass the external build directory}")
mode=${2:?gpu or xvfb}
out=${3:?new output directory}
shift 3
: "${TRIAL_ELECTRON:?}"
export TRIAL_OWNER=$t/owner GENTRIX_CHAT=$t/chat/dist GENTRIX_SDK=$t/sdk
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1
export GENTRIX_BACKEND=$mode RUNE_UNIX_BACKEND=x11 QT_QPA_PLATFORM=xcb
if [[ $mode == xvfb ]]; then export VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}; else unset VK_DRIVER_FILES; fi
if (($# == 0)); then set -- egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk; fi
bash "$m/../integrated/measure.sh" "$out" --matrix "$t/packed" "$@"
