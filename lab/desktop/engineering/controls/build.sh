#!/bin/bash
# Use the locked dependencies of the desktop trials in a private build directory.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
mkdir -p "${1:?output directory}/release"
out=$(realpath "$1/release")
shift
if (( $# == 0 )); then
    set -- egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron
fi
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-2} RUSTFLAGS='-C codegen-units=16'
for client; do
    [[ $client =~ ^[a-z]+$ ]]
    bash "$here/$client/build.sh" "$out"
    test -x "$out/$client/run"
done
