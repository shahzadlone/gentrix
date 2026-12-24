#!/bin/bash
# Run from the checkout. OUT is a disposable directory outside the source tree.
set -euo pipefail
src=$(realpath lab/desktop/wide)
out=${1:?bash lab/desktop/wide/build.sh OUT [names...]}
shift
mkdir -p "$out/bin"
out=$(realpath "$out")
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_INCREMENTAL=0
profile=${WIDE_PROFILE:-dev}
case "$profile" in
    release) sub=release;;
    dev) sub=debug;;
    *) echo 'WIDE_PROFILE must be dev or release' >&2; exit 2;;
esac
if (($# == 0)); then set -- egui iced slint gpui dioxus freya floem vizia rune qt swing imgui tk; fi
for name; do
    case "$name" in
        qt) g++ -std=c++20 -fPIC -O2 -o "$out/bin/qt" "$src/../next/selection/pick.cpp" $(pkg-config --cflags --libs Qt6Quick);;
        tk) printf '#!/bin/bash\nexec python3 %q\n' "$src/tk/view.py" > "$out/bin/tk";;
        swing)
            javac -encoding UTF-8 -d "$out/swing" "$src/swing/Viewer.java"
            printf '#!/bin/bash\nexec java -cp %q Viewer\n' "$out/swing" > "$out/bin/swing";;
        imgui)
            # Dear ImGui 1.92.5, GLFW 3.5.1. Keep the checkout outside Gentrix.
            ui=${IMGUI_ROOT:?path to the upstream v1.92.5 source}
            g++ -std=c++20 -O2 -pthread -I"$ui" -I"$ui/backends" "$src/imgui/main.cpp" \
                "$ui"/imgui{,_draw,_tables,_widgets}.cpp "$ui"/backends/imgui_impl_{glfw,opengl3}.cpp \
                $(pkg-config --cflags --libs glfw3 gl) -o "$out/imgui-view"
            printf '#!/bin/bash\nexec %q %q\n' "$out/imgui-view" "$(fc-match 'DejaVu Sans Mono' -f '%{file}')" > "$out/bin/imgui";;
        *)
            case "$name" in
                gpui) manifest=$src/../gpui/Cargo.toml; binary=pick;;
                rune) manifest=$src/../rune/Cargo.toml; binary=selection;;
                egui|iced|slint|dioxus|freya|floem|vizia)
                    manifest=$src/$name/Cargo.toml
                    binary=$(cargo metadata --format-version=1 --no-deps --manifest-path "$manifest" | jq -r '.packages[0].targets[]|select(.src_path|endswith("/src/main.rs"))|.name');;
                *) echo "Unknown presenter: $name" >&2; exit 2;;
            esac
            export CARGO_TARGET_DIR="$out/target-$name"
            cargo build --locked --profile "$profile" --manifest-path "$manifest" --bin "$binary"
            ln -sf "$CARGO_TARGET_DIR/$sub/$binary" "$out/bin/$name";;
    esac
    chmod +x "$out/bin/$name"
done
