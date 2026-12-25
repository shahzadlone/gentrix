#!/bin/bash
# Cross-link the *matrix* C++ adapters on Linux; no Wine, SDK install or execution.
# Extract the archives identified in results.json into private directories first.
# MINGW=llvm-mingw-... QTTGT=clang64 GLFW=glfw-3.5.1.bin.WIN64 IMGUI_ROOT=... bash mingw.sh OUT
set -euo pipefail
umask 077
src=$(cd "$(dirname "$0")/../../matrix" && pwd)
out=${1:?new directory for the Windows applications}
cxx=${MINGW:?}/bin/x86_64-w64-mingw32-g++
qt=${QTTGT:?}/include/qt6
im=${IMGUI_ROOT:?}
mkdir -p "$out"/{qt,imgui}
"$cxx" -std=c++20 -isystem "$qt" -isystem "$qt/QtWidgets" -isystem "$qt/QtGui" -isystem "$qt/QtCore" \
    "$src/qt.cpp" -L"$QTTGT/lib" -lQt6Widgets -lQt6Gui -lQt6Core -o "$out/qt/desk.exe"
"$cxx" -std=c++20 -I"$im" -I"$im/backends" -I"${GLFW:?}/include" "$src/imgui.cpp" \
    "$im"/imgui{,_draw,_tables,_widgets}.cpp "$im"/backends/imgui_impl_{glfw,opengl3}.cpp \
    -L"$GLFW/lib-mingw-w64" -lglfw3dll -lopengl32 -lgdi32 -o "$out/imgui/desk.exe"
# These are thin adapters. The target still needs Qt DLLs, its QPA plugin,
# GLFW, libc++/unwind from the matching ABI, and fonts (see smoke.py).
for app in qt imgui; do
    "$MINGW/bin/llvm-readobj" --file-headers --coff-imports "$out/$app/desk.exe" |
        grep -E 'Format:|Machine:|Name: |Symbol: (ReadFile|PeekNamedPipe|_setmode)'
done
