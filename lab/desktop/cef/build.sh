#!/bin/sh
# Usage: sh build.sh /absolute/path/to/cef_linux64_minimal /absolute/output/dir
set -eu
cef=${1:?CEF Linux binary distribution}
out=${2:?output directory}
mkdir -p "$out"
# Use the Linux user-namespace sandbox; no privileged setuid helper installed.
ln -sfn "$cef"/Resources/* "$cef"/Release/*.so* "$cef"/Release/*.bin \
    "$cef"/Release/vk_swiftshader_icd.json "$out/"
"${CXX:-c++}" -std=c++20 -O2 -pthread -Wall -Wextra -DCEF_API_VERSION=15600 \
    -isystem "$cef" "$(dirname "$0")/sidecar.cc" -L"$out" -Wl,-rpath,'$ORIGIN' \
    -lcef -lEGL -lGL -o "$out/cef-host"
