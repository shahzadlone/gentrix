#!/usr/bin/env bash
# Q=QEMU_PREFIX [GUEST_KERNEL=...] bash cold/run.sh STAGE NEW_OUTPUT
# Linux x86_64, KVM, static BusyBox, glibc, bash, rustc, cpio, mke2fs, Python 3.
# Only the two guests mount the new raw disk. No host shares or virtual NICs.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
stage=$(realpath -e "${1:?private runtime stage}")
q=$(realpath -e "${Q:?QEMU prefix}")
kernel=$(realpath -e "${GUEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}")
mkdir -- "${2:?new output directory}"
out=$(realpath "$2")
work=$(mktemp -d "$out/cold.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/ram/{bin,dev,lib64,proc,stage/lib,state,sys,tmp,usr}
cd "$work/ram"
cp "$here/init" init
chmod 700 init
cp "$(command -v busybox)" bin/busybox
cp "$(command -v bash)" bin/bash
cp -L "$stage"/{runtime,owner-candidate,decision-owner} stage/
cp -L "$stage"/lib/{libdefra_ffi.so,libghostty-vt.so.1} stage/lib/
rustc --edition=2024 -C strip=symbols "$here/client.rs" -o stage/client
# Also resolve the staged libraries for children that clear their environment.
ln -s stage/lib lib
ln -s bin sbin
ln -s ../bin usr/bin
ln -s ../lib usr/lib
cp -L /lib64/ld-linux-x86-64.so.2 lib64/
LD_LIBRARY_PATH="$PWD/stage/lib" ldd bin/bash stage/{runtime,owner-candidate,decision-owner,client} >../libs
if grep 'not found' ../libs >&2; then exit 1; fi
while read -r name file; do
    if [[ ! -e lib/$name ]]; then cp -L "$file" "lib/$name"; fi
done < <(awk '$1 !~ /\// && $2 == "=>" && $3 ~ /^\// {print $1, $3}' ../libs)
find . -print0 | cpio --null -o -H newc --owner=0:0 >../boot.cpio
cd ..
Q="$q" GUEST_KERNEL="$kernel" python3 -IBu "$here/boot.py" "$out"
