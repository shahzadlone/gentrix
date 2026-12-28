#!/bin/bash
# Stage only a disposable initramfs. Do not install a library on the host.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
base="$here/../../../../workbench"
export DEFRA_KIT=$(realpath "${DEFRA_KIT:?workbench kit}")
(cd "$DEFRA_KIT" && echo '64ee011709b74e688352456a0ebf6f2ac28b0f6b110ca9e101fb7393ea1cd934  libdefra_ffi.so' | sha256sum -c -)
mkdir "${1:?new staging directory}"
cd "$1"
mkdir -p src ram/{lib,lib64,bin,tmp,small,state,sys,proc,dev}
cp "$base"/{Cargo.lock,Cargo.toml,build.rs} .
# Extend the adapter in its own module to reuse the private transaction ABI.
# Neither the workbench nor the native library is modified.
cat "$base/src/catalog.rs" "$here/ledger.rs" >src/catalog.rs
cp "$here"/{main.rs,auth.rs} src/
CARGO_TARGET_DIR="$PWD/target" cargo build --release --locked
cp target/release/gentrix-workbench ram/bin/recipient
cd ram
touch gentrix-receipt-image
cp "$here/../../resumption/receipt/init" init; chmod 700 init
cp "$(command -v busybox)" bin/
export LD_LIBRARY_PATH="$DEFRA_KIT"
while read -r file; do cp -L "$file" "lib/${file##*/}"; done < <(ldd bin/recipient | awk '/=> \//{print $3}')
test -s lib/libdefra_ffi.so
cp -L /lib64/ld-linux-x86-64.so.2 lib64/
ln -s bin sbin
mkdir usr
ln -s ../bin usr/bin
ln -s ../lib usr/lib
find . -print0 | cpio --null -o -H newc --owner=0:0 >../boot.cpio
