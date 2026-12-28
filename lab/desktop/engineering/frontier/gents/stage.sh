#!/usr/bin/env bash
# Online phase only: extract the verified vendor .deb and Arch runtime overlays.
set -euo pipefail
umask 077
mkdir -m 700 "${1:?new directory on an executable local volume}"
cd "$1"
get() {
    curl -qfsSL "$1" -o "$2"
    echo "$3  $2" | sha256sum -c -
}
get https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-desktop_1.0.0-rc8_amd64.deb desktop.deb \
    43b8c5a4d45d82056a5ebb6adb9493ecaa3fa637bd2a814b73293ed087010939
bsdtar -xf desktop.deb
mkdir pkg deps
bsdtar -xf data.tar.* -C pkg
while read -r name version digest; do
    file=$name-$version-x86_64.pkg.tar.zst
    get "https://archive.archlinux.org/packages/${name:0:1}/$name/$file" "$file" "$digest"
    bsdtar -xf "$file" -C deps usr
done <<'ARCH'
enchant 2.8.21-1 019efd404da395c3d0c4e8a1aa15ced72d340b1b9f18900a538e13d8f917c75e
harfbuzz-icu 15.2.0-1 0bcf852bf5b9baf13237d5ab905050faf9672830d92fad2be680d0c8cb8ad860
hyphen 2.8.10-1 6ecf8b40e864a454179a063c0a5b892c4e4121eb09466d7d1536d1d94117ea32
libyuv r2921+644251f25-1 953c7ee536b35be829a3cc8c614f9a0b553830f5d4d030f35fc452d0199612ce
libavif 1.4.2-1 296986d8795009e86279608a311c580154d84b82d53365495d76cf28ef375441
libmanette 0.2.13-2 37ff8274c77c8092ee5b30e34e53533157e18ead998670a21fa3ae7d67355932
woff2 1.0.3-1 9d234605d339abaa94716e8c7bd8358cee73bcec53d41de37629aa5d8379095a
xdg-dbus-proxy 0.1.9-1 b8e196bf980b870e53e1b91a4937f9c8294d9596f92d45041b54542a1b96e714
webkit2gtk-4.1 2.54.4-1 f83a5ea56896182017db05c8af3dd6bcc393b2f2c340e458ee3525688ad3d2dd
xorg-server-xephyr 21.1.26-1 599d85569d0a99c83b2e4529c009f03c6921db428aa14f28aecc36cf7362f714
libdbusmenu-glib 18.10.20180917-2 cd95a3dd2ab7de4a1f0295bcdbe4db1ae7b35771e195faf2696bc94659c6bd60
libdbusmenu-gtk3 18.10.20180917-2 4b5ce5d42a2357ddc6924259df2579f4f231813fdf6fe42f00059bfe75d8b10d
libayatana-appindicator 0.6.1-1 b903f60cb7e954c95f53850d41ca5c6d11beeb8650d187d7ea75751b0551c217
ARCH
