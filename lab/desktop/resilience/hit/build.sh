#!/bin/bash
# Usage: bash build.sh PRIVATE_BUILD_DIR {rune,iced,swing,imgui}...
set -euo pipefail
umask 077
d=$(realpath "$(dirname "$0")/../..")
root=$(realpath -m "${1:?private build root}")
shift
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
for name in "$@"; do
    case $name in iced|rune|swing|imgui) ;; *) exit 2;; esac
    out=$root/release/$name
    mkdir -p "$out"
    case $name in
        swing)
            mkdir -p "$root/classes"
            javac -encoding UTF-8 -d "$root/classes" "$d/matrix/Desk.java"
            jar --create --file "$out/desk.jar" --main-class Desk -C "$root/classes" . ;;
        imgui)
            g++ -std=c++20 -O2 -pthread -I"${IMGUI_ROOT:?}" -I"$IMGUI_ROOT/backends" "$d/matrix/imgui.cpp" \
                "$IMGUI_ROOT"/imgui{,_draw,_tables,_widgets}.cpp "$IMGUI_ROOT"/backends/imgui_impl_{glfw,opengl3}.cpp \
                $(pkg-config --cflags --libs glfw3 gl) -o "$out/desk" ;;
        *)
            src=$d/rune
            if [[ $name == iced ]]; then src=$d/wide/iced; fi
            cargo build --offline --locked --release --manifest-path "$src/Cargo.toml" --target-dir "$root/target-$name" --bin desk
            cp "$root/target-$name/release/desk" "$out/desk" ;;
    esac
done
