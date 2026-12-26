#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
out=$1/imgui
mkdir -p "$out"
ui=${IMGUI_ROOT:?path to Dear ImGui v1.92.5 sources}
g++ -std=c++20 -O2 -pthread -I"$ui" -I"$ui/backends" \
    -DBODY_FONT="\"$(fc-match 'Noto Sans' -f '%{file}')\"" \
    -DBOLD_FONT="\"$(fc-match 'Noto Sans:style=Bold' -f '%{file}')\"" \
    -DMONO_FONT="\"$(fc-match 'Noto Sans Mono' -f '%{file}')\"" \
    "$here/main.cpp" "$ui"/imgui{,_draw,_tables,_widgets}.cpp \
    "$ui"/backends/imgui_impl_{glfw,opengl3}.cpp \
    $(pkg-config --define-prefix --cflags --libs glfw3 gl) -o "$out/run"
