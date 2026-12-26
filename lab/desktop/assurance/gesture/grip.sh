#!/bin/bash
# Make only the drag handle non-selectable. Do not suppress transcript selection.
set -euo pipefail
umask 077
base=$(realpath "${1:?matrix variants with pointer callbacks}")
out=${2:?fresh control build directory}
mkdir "$out"
mkdir "$out/release"
for name in egui iced slint gpui dioxus freya floem vizia rune qt gtk swing imgui tk; do
    ln -s "$base/release/$name" "$out/release/$name"
done
cp -R "$(realpath "$base/release/electron")" "$out/release/"
printf '\n.text h2 { user-select: none; }\n' >> "$out/release/electron/electron/workspace.css"
