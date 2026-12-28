#!/bin/bash
# Extract a known Fcitx + Pinyin set for run.sh without installing system packages.
set -euo pipefail
umask 077
mkdir "${1:?new prefix}"
root=$(realpath "$1")
while read -r package version sha; do
    file="$package-$version-x86_64.pkg.tar.zst"
    curl -fsSL "https://archive.archlinux.org/packages/${package:0:1}/$package/$file" -o "$root/$file"
    echo "$sha  $root/$file" | sha256sum -c -
    bsdtar -xf "$root/$file" -C "$root" usr
done <<'PINS'
enchant 2.8.21-1 019efd404da395c3d0c4e8a1aa15ced72d340b1b9f18900a538e13d8f917c75e
xcb-imdkit 1.0.11-1 e4bbbc5a8c2609667bc14c96860be0eddac6163bf811055f1d8073873dfadbb4
yoga 3.2.2-1 77d0837716bd5194e0d941e54897ec7d47b04d52b41ab4d634fad8cf03b007d7
fcitx5 5.1.25-1 ef60b2a4282ba0dd7d25d6653ae63a70546c43cb0e2a051f33c625ba17d2573e
fcitx5-qt 5.1.17-1 ffaaaceb0b4718784d260ff10a2cbb2bebcbe64a480d1060915b321389689f70
libime 1.1.18-1 79137d558dbe50728ae7a34e5bea372517625407e2a2e6fcadef792fd6b568db
marisa 0.3.1-2 1f0a5e45964e504ce50842a66f26f412bd794911decd00a1fe65d68382ede69a
opencc 1.4.2-1 825ffb880eca59dd6546b34659bc33e6d01ba387af97e2c6a7427e0fdaf8d947
fcitx5-chinese-addons 5.1.16-1 5a54af79bd5786ba0e834b29303707fc59c516b62c194d6469d2c334016924f2
PINS
