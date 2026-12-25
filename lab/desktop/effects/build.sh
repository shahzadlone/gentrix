#!/bin/bash
# Keep all build products outside the checkout. Preload the matrix build environment.
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")/controls")
lab=$(realpath "$src/../..")
t=${1:?new build directory}
mkdir "$t"; t=$(realpath "$t")
mkdir "$t"/{bin,swing}
: "${TRIAL_ELECTRON:?}" "${IMGUI_ROOT:?}"
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_DEV_OPT_LEVEL=0 CARGO_INCREMENTAL=0 RUSTFLAGS='-C codegen-units=16'
for name in egui iced slint gpui dioxus freya floem vizia rune; do
    (
        extra=()
        case $name in gpui|rune) project=$lab/$name;; *) project=$lab/wide/$name;; esac
        case $name in
            freya) if [[ -n ${FREYA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$FREYA_SKIA; fi;;
            vizia) if [[ -n ${VIZIA_SKIA:-} ]]; then export SKIA_BINARIES_URL=$VIZIA_SKIA; fi;;
            dioxus)
                extra=(--features compose-clipboard)
                for package in vello_cpu vello_common anyrender_vello_cpu pick-dioxus; do
                    extra+=(--config "profile.dev.package.$package.opt-level=2")
                done;;
        esac
        export CARGO_TARGET_DIR=$t/target-$name
        cargo build --locked --offline --manifest-path "$project/Cargo.toml" --bin compose "${extra[@]}"
        ln -s "$CARGO_TARGET_DIR/debug/compose" "$t/bin/$name"
    )
done
launcher() {
    local bin=$t/bin/$1; shift
    { printf '#!/bin/bash\nexec'; printf ' %q' "$@"; printf '\n'; } > "$bin"
    chmod +x "$bin"
}
g++ -std=c++20 -fPIC -O2 -o "$t/bin/qt" "$src/qt.cpp" $(pkg-config --cflags --libs Qt6Widgets)
launcher electron "$TRIAL_ELECTRON" --ozone-platform=x11 --force-renderer-accessibility "$src/electron/main.cjs"
for app in gtk tk; do launcher "$app" python3 "$src/${app}_compose.py"; done
javac -encoding UTF-8 -d "$t/swing" "$src/Compose.java"
launcher swing java -Dsun.java2d.uiScale=1 -cp "$t/swing" Compose
ui=$IMGUI_ROOT
g++ -std=c++20 -O2 -pthread -DIMGUI_USE_WCHAR32 -I"$ui" -I"$ui/backends" "$src/imgui.cpp" \
  "$ui"/imgui{,_draw,_tables,_widgets}.cpp "$ui"/backends/imgui_impl_{glfw,opengl3}.cpp \
  "$ui/misc/cpp/imgui_stdlib.cpp" $(pkg-config --cflags --libs glfw3 gl) -o "$t/imgui-compose"
launcher imgui "$t/imgui-compose" "$(fc-match -f '%{file}' 'DejaVu Sans')" "$(fc-match -f '%{file}' 'DejaVu Sans:bold')" \
  "$(fc-match -f '%{file}' 'Noto Sans CJK SC')" "$(fc-match -f '%{index}' 'Noto Sans CJK SC')"
