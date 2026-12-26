#!/bin/bash
set -eu
here=$(realpath "$(dirname "$0")")
src=${1:?separate output directory}/swing
mkdir -p "$src"
cp "$here/build.sh" "$src/"
patch --batch --forward --fuzz=0 -o "$src/Gentrix.java" "$here/Gentrix.java" "$here/keyboard.patch"
bash "$src/build.sh" "$1/release"
