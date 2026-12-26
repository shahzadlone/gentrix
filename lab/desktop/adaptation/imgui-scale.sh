#!/bin/bash
# Same current source and GLFW for both builds. Only the redraw rule differs.
set -euo pipefail
umask 077
base=$(realpath "$(dirname "$0")/../matrix")
root=$(realpath "${1:?scratch root}")
: "${IMGUI_ROOT:?set the existing matrix Dear ImGui checkout}"
mkdir -p "$root"/{passive,redraw}/imgui
# Reuse the last complete CPU frame. Never keep the compositor awake on a timer.
sed -e '/^    bool pending = false, closed = false;/a\    int drawnWidth = 0, drawnHeight = 0;' \
    -e '/^        if (!done) {/i\        int width, height;\n        glfwGetFramebufferSize(window, \&width, \&height);\n        if (drawnWidth > 0 \&\& width > 0 \&\& height > 0 \&\& (width != drawnWidth || height != drawnHeight)) done = true;' \
    -e '/^        glfwPollEvents();/a\        glfwGetFramebufferSize(window, \&drawnWidth, \&drawnHeight);' \
    "$base/imgui.cpp" >"$root/redraw.cpp"
common=(-std=c++20 -O2 -pthread -I"$IMGUI_ROOT" -I"$IMGUI_ROOT/backends")
# One shared set of backend object files.
(
    cd "$root"
    g++ "${common[@]}" $(pkg-config --cflags glfw3 gl) -c "$IMGUI_ROOT"/imgui{,_draw,_tables,_widgets}.cpp \
        "$IMGUI_ROOT"/backends/imgui_impl_{glfw,opengl3}.cpp
    for mode in passive redraw; do
        source=$base/imgui.cpp
        if [[ $mode == redraw ]]; then source=$root/redraw.cpp; fi
        g++ "${common[@]}" $(pkg-config --cflags glfw3 gl) "$source" imgui*.o \
          $(pkg-config --libs glfw3 gl) -o "$mode/imgui/desk"
    done
)
