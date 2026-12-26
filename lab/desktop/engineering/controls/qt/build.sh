#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
mkdir -p "$1/qt"
g++ -std=c++20 -O2 -fPIC "$here/main.cpp" $(pkg-config --cflags --libs Qt6Widgets) -o "$1/qt/run"
