#!/bin/bash
set -euo pipefail
here=$(realpath "$(dirname "$0")")
out=$(realpath "${1:?scratch directory}")
ui=${IMGUI_ROOT:?}
cd "$here"
cxx=(c++ -std=c++20 -fPIC -O2 -Wall -Wextra)
"${cxx[@]}" -shared draw.cpp $(pkg-config --cflags --libs epoxy) -o "$out/libprism.so"
extra=(-L"$out" -lprism '-Wl,-rpath,$ORIGIN')
"${cxx[@]}" qt.cpp $(pkg-config --cflags --libs Qt6OpenGLWidgets) "${extra[@]}" -o "$out/qt"
"${cxx[@]}" gtk.cpp $(pkg-config --cflags --libs gtk4) "${extra[@]}" -o "$out/gtk"
"${cxx[@]}" -I"$ui" -I"$ui/backends" imgui.cpp "$ui"/imgui{,_draw,_tables,_widgets}.cpp \
    "$ui"/backends/imgui_impl_{glfw,opengl3}.cpp $(pkg-config --cflags --libs glfw3 gl) "${extra[@]}" -o "$out/imgui"
