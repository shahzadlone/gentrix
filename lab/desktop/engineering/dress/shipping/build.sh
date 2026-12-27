#!/bin/bash
# Build a visible second revision without overwriting the surface specimens or shared targets.
set -euo pipefail
umask 077
surface=$(realpath "$(dirname "$0")/../../surface")
cache=$(realpath "${1:?native cache}")
mkdir "${2:?new revision directory}"
out=$(realpath "$2")
mkdir "$out/cache" "$out/src"
for name in qt egui gpui; do
    cp -R "$surface/$name" "$out/src/"
    src=$out/src/$name
    if [[ $name != qt ]]; then
        mkdir "$out/cache/$name"
        cp -a --reflink=auto "$cache/$name"/{Cargo.toml,Cargo.lock,target} "$out/cache/$name/"
    fi
    # Both the painted wordmark and the native window title change, not the wire or state model.
    sed -i 's/"Gentrix/"GX 2/g' "$src"/main.*
    bash "$src/build.sh" "$out/cache" "$out/$name"
done
