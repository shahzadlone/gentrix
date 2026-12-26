#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
mkdir -p "$1/gtk"
g++ -std=c++20 -O2 "$here/main.cpp" $(pkg-config --cflags --libs gtk4) -o "$1/gtk/run"
