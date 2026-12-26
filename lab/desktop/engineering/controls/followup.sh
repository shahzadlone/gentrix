#!/bin/bash
# After run.sh, keep every variant separate from the original release and its results.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
base=$(realpath "${1:?baseline controls build directory}")
r=$(realpath "${2:?private root holding native/}")
bridge=${3:?extracted JDK 21 ATK wrapper lib directory}
[[ -d $r/native && -e $bridge/libatk-wrapper.so ]]
export NATIVE_CACHE=${NATIVE_CACHE:-$base/release}
unset GENTRIX_ATK_BRIDGE
bash "$here/variants.sh" "$base/release" "$r/alt" egui slint iced
for client in gpui slint swing; do bash "$here/$client/keyboard.sh" "$r/keyboard"; done
for client in dioxus vizia; do bash "$here/$client/variant.sh" "$r/keyboard"; done
mkdir -p "$r/profile/release"
for binary in "$base"/release/*/run; do
    name=$(basename "${binary%/run}")
    case $name in
        egui) from=$r/alt;;
        slint|gpui|swing) from=$r/keyboard;;
        *) from=$base;;
    esac
    ln -s "$from/release/$name" "$r/profile/release/"
done
failed=0
trial() {
    local build=$1 dir=$2 route=$3 mode=$4 screen=755
    shift 4
    if [[ $route == xvfb ]]; then screen=845; fi
    if ! GENTRIX_LIVE_DISPLAY=$screen LIVE_PATH=$route bash "$here/../../composition/live/run.sh" \
        "$build" "$r/$dir" "--$mode" "$@" >"$r/$dir.log" 2>&1; then
        echo "Incomplete: $dir" >&2
        failed=1
    fi
}
GENTRIX_ATK_BRIDGE=$bridge trial "$base" traversal xvfb traversal
GENTRIX_ATK_BRIDGE=$bridge trial "$base" swing-atk xvfb controls --access swing
trial "$r/alt" alt-tree xvfb controls --access egui slint
trial "$r/alt" alt-traversal xvfb traversal egui slint
trial "$r/keyboard" keys-traversal xvfb traversal gpui slint
for c in vizia dioxus; do
    trial "$r/keyboard" "$c-traversal" xvfb traversal "$c"
    trial "$r/keyboard" "$c-interrupt" gpu controls --interrupt "$c"
done
trial "$r/alt" alt-software xvfb controls egui
SLINT_BACKEND=winit-femtovg trial "$r/alt" alt-repaint gpu controls egui slint
SLINT_BACKEND=winit-femtovg trial "$r/alt" alt-variants gpu controls --reverse egui slint
ICED_BACKEND=wgpu trial "$r/alt" alt-iced gpu controls iced
ICED_BACKEND=wgpu trial "$r/alt" alt-iced-reverse gpu controls --reverse iced
trial "$r/alt" alt-keys gpu controls --pulse egui
trial "$r/keyboard" swing-flush xvfb controls swing
trial "$r/keyboard" swing-sync gpu controls swing
trial "$r/keyboard" swing-reverse gpu controls --reverse swing
trial "$r/keyboard" swing-keys gpu controls --pulse swing
trial "$r/profile" profile-crowd gpu crowd --hold-setup
trial "$r/profile" profile-opposite gpu crowd --hold-setup --reverse
SLINT_BACKEND=winit-femtovg ICED_BACKEND=wgpu trial "$r/alt" alt-interrupt gpu controls --interrupt egui slint iced
trial "$r/keyboard" keys-interrupt gpu controls --interrupt slint gpui
export GENTRIX_ATK_BRIDGE=$bridge
trial "$r/keyboard" swing-interrupt gpu controls --interrupt swing
trial "$base" interrupt gpu controls --interrupt
trial "$base" assist-first gpu controls --interrupt --assist-first --reverse
trial "$r/profile" profile-assist gpu controls --interrupt --assist-first --reverse egui gpui slint swing
exit "$failed"
