#!/usr/bin/env bash
set -euo pipefail
here=$(realpath "$(dirname "$0")")
"${CXX:-c++}" -std=c++20 -fPIC -Wall -Wextra "$here/host.cpp" -o conversation-host $(pkg-config --cflags --libs Qt6Widgets)
