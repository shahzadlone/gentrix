#!/bin/bash
set -euo pipefail
here=$(realpath "$(dirname "$0")")
mkdir -p "${2:?output directory}"
g++ -std=c++20 -O2 -fPIC "$here/main.cpp" $(pkg-config --cflags --libs Qt6Widgets) -o "$2/desk"
