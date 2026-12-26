#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
out=$1/quick
mkdir -p "$out"
cp "$here/Main.qml" "$out/"
printf '%s\n' '<RCC><qresource><file>Main.qml</file></qresource></RCC>' > "$out/desk.qrc"
"$(qmake6 -query QT_INSTALL_LIBEXECS)/rcc" "$out/desk.qrc" -o "$out/desk.cpp"
g++ -std=c++20 -O2 -fPIC "$here/main.cpp" "$out/desk.cpp" $(pkg-config --cflags --libs Qt6Quick) -o "$out/run"
