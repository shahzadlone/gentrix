#!/bin/bash
# Build in a disposable directory outside Gentrix. The adapter archives are
# deliberately thin: system toolkits, interpreters and the sidecar stay separate.
set -euo pipefail
umask 077
m=$(realpath "$(dirname "$0")")
t=${1:?pass a new external directory}
: "${GENTS_ROOT:?}" "${IMGUI_ROOT:?}"
mkdir "$t"
t=$(realpath "$t")
mkdir "$t"/{bin,chat,swing}
bash "$m/../integrated/build-owner.sh" "$t"
cp "$m/../wide/gents/"{build.ts,bun.lock,package.json,pane.jsx,shell.html,surface.css,sessions.json} "$t/chat/"
(cd "$t/chat" && bun install --frozen-lockfile --ignore-scripts && bun run build)
SDK_BUNDLE=$t/sdk bash "$m/sdk/replay.sh" >"$t/sdk.json"
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
for name in egui iced slint gpui dioxus freya floem vizia rune; do
    case $name in
        gpui|rune) src=$m/../$name;;
        *) src=$m/../wide/$name;;
    esac
    (
        # Different upstream builds. A cached archive must match the lockfile.
        case $name in
            freya) if [[ -n ${FREYA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$FREYA_SKIA; fi;;
            vizia) if [[ -n ${VIZIA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$VIZIA_SKIA; fi;;
        esac
        CARGO_TARGET_DIR=$t/target-$name cargo build --locked --release --manifest-path "$src/Cargo.toml" --bin desk
    )
done
g++ -std=c++20 -O2 -fPIC -o "$t/bin/qt" "$m/qt.cpp" $(pkg-config --cflags --libs Qt6Widgets)
javac -encoding UTF-8 -d "$t/swing" "$m/Desk.java"
g++ -std=c++20 -O2 -pthread -I"$IMGUI_ROOT" -I"$IMGUI_ROOT/backends" "$m/imgui.cpp" \
    "$IMGUI_ROOT"/imgui{,_draw,_tables,_widgets}.cpp "$IMGUI_ROOT"/backends/imgui_impl_{glfw,opengl3}.cpp \
    $(pkg-config --cflags --libs glfw3 gl) -o "$t/imgui-view"
python3 "$m/package.py" "$t" "$t/packed"
