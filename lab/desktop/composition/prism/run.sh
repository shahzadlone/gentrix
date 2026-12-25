#!/bin/bash
set -euo pipefail
here=$(realpath "$(dirname "$0")")
bin=$(realpath "${1:?prism adapter directory}")
release=$(realpath "${2:?matrix release directory}")
mode=${3:?gpu or xvfb}
out=${4:?new output directory}
shift 4
export LD_LIBRARY_PATH=$bin:${LD_LIBRARY_PATH:-} LIGHT_GLSL=$here/light.glsl
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 RUNE_UNIX_BACKEND=x11 QT_QPA_PLATFORM=xcb WINIT_X11_SCALE_FACTOR=1
export GENTRIX_BACKEND=$mode
if [[ $mode == xvfb ]]; then export VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}; else unset VK_DRIVER_FILES; fi
exec bash "$here/../../integrated/measure.sh" "$out" --prism "$bin" "$release" "$@"
