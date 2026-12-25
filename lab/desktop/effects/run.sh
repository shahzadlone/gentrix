#!/bin/bash
# Independent of the OS input method and clipboard. Use only the isolated study driver.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
bin=$(realpath "${1:?control bin directory}")
mode=${2:?gpu or xvfb}
out=${3:?new private output directory}
shift 3
driver=--effects
if [[ ${1:-} == --replay ]]; then driver=$1; shift; fi
root=$(realpath "${ACCESS_PREFIX:?extracted Fcitx, Chinese addons, libime, xclip, GTK and Qt plugins}")
export GENTRIX_BACKEND=$mode ACCESS_PREFIX=$root
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1 RUNE_UNIX_BACKEND=x11 QT_QPA_PLATFORM=xcb
export PATH="$root/bin:$PATH" LD_LIBRARY_PATH="$root/lib:${LD_LIBRARY_PATH:-}" QT_PLUGIN_PATH=$root/lib/qt6/plugins
export QT_IM_MODULE=fcitx GTK_IM_MODULE=fcitx GTK_PATH=$root/lib/gtk-4.0 FCITX_ADDON_DIRS=$root/lib/fcitx5 XDG_DATA_DIRS=$root/share:/usr/share
if [[ $mode == xvfb ]]; then export VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}; else unset VK_DRIVER_FILES; fi
if ! (($#));then set -- egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk;fi
exec bash "$here/../integrated/measure.sh" "$out" "$driver" "$bin" "$@"
