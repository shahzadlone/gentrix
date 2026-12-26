#!/bin/bash
# Reuse each matrix dependency lock, not its precompiled widget tree.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
d=$(realpath "$here/../..")
mkdir -p "${1:?external build directory}"; out=$(realpath "$1"); shift
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-3} RUSTFLAGS='-C codegen-units=16'
if (( $# == 0 )); then set -- egui iced slint gpui dioxus freya floem vizia rune qt quick gtk swing tk imgui electron; fi
for name; do
    dst=$out/release/$name
    mkdir -p "$dst"
    case $name in
        qt) g++ -std=c++20 -O2 -fPIC -o "$dst/desk" "$here/qt.cpp" $(pkg-config --cflags --libs Qt6Widgets);;
        quick) g++ -std=c++20 -O2 -fPIC -DQUICK -o "$dst/desk" "$here/qt.cpp" $(pkg-config --cflags --libs Qt6Quick);;
        gtk|tk) cp "$here"/{"$name.py",events.py} "$dst"; mv "$dst/$name.py" "$dst/desk.py";;
        electron) mkdir -p "$dst/electron"; cp "$here"/electron/* "$dst/electron";;
        swing) mkdir -p "$out/swing"; javac -encoding UTF-8 -d "$out/swing" "$here/Stage.java"
               jar --create --file "$dst/desk.jar" --main-class Stage -C "$out/swing" .;;
        imgui) g++ -std=c++20 -O2 -pthread -I"${IMGUI_ROOT:?}" -I"$IMGUI_ROOT/backends" "$here/imgui.cpp" \
               "$IMGUI_ROOT"/imgui{,_draw,_tables,_widgets}.cpp "$IMGUI_ROOT"/backends/imgui_impl_{glfw,opengl3}.cpp \
               $(pkg-config --cflags --libs glfw3 gl) -o "$dst/desk";;
        egui|iced|slint|gpui|dioxus|freya|floem|vizia|rune)
            src=$d/wide/$name
            case $name in
                gpui|rune) src=$d/$name;;
            esac
            target=$out/$name
            mkdir -p "$target/src"
            cp "$src"/Cargo.{toml,lock} "$target"
            cp "$here/pipe.rs" "$target/src"
            cp "$here/$name.rs" "$target/src/main.rs"
            (
                case $name in
                    freya) if [[ -n ${FREYA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$FREYA_SKIA; fi;;
                    vizia) if [[ -n ${VIZIA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$VIZIA_SKIA; fi;;
                esac
                cargo build --locked --release --manifest-path "$target/Cargo.toml" --target-dir "$target/target"
            )
            cp "$target/target/release/$(sed -nE 's/^name = "(.*)"/\1/p' "$src/Cargo.toml")" "$dst/desk";;
        *) echo "Unknown client: $name" >&2; exit 2;;
    esac
    echo "Built $name"
done
