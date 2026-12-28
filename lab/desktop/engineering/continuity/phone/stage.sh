#!/usr/bin/env bash
# Download into a new user-private staging directory, never install into the host.
set -euo pipefail
umask 077
mkdir -m700 "${1:?new private staging directory}"
cd "$1"
get() {
    curl -qfsSL "$1" -o "$2"
    echo "$3  $2" | sha256sum -c -
}
get https://downloads.sourceforge.net/project/android-x86/Release%209.0/android-x86_64-9.0-r2.iso android.iso f7eb8fc56f29ad5432335dc054183acf086c539f3990f0b6e9ff58bd6df4604e
bsdtar xf android.iso kernel initrd.img
get https://f-droid.org/repo/acr.browser.lightning_101.apk browser.apk 820f4f9977a20b060b4091db2b35cff8cd360e060f94aa742255c845747a2d7f
get https://archive.archlinux.org/packages/a/android-tools/android-tools-37.0.1-3-x86_64.pkg.tar.zst adb.pkg 052b1d8a4596164a93b998d293407bb263f08ed46bfc6a4e29da315528e6ecbb
get https://archive.archlinux.org/packages/p/protobuf/protobuf-37.1-1-x86_64.pkg.tar.zst pb.pkg 0a8d98aa8feca4dd04bde2b344bc178f174f4d83fecdbc39d3706502851748e4
bsdtar xf adb.pkg usr/bin/adb
bsdtar xf pb.pkg 'usr/lib/*.so.*'
