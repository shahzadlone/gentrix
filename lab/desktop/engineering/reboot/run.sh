#!/bin/bash
# Linux, ext4 and virtio-pci/blk built into the test kernel, static BusyBox.
# Only create a new regular file. No privileged mounts, host disks or network.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
keeper=$(realpath -e "${1:?release keeper}")
mkdir "${2:?new external work directory}"
out=$(realpath "$2")
export GUEST_KERNEL=${GUEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}
mkdir -p "$out"/ram/{bin,lib,lib64,dev,proc,sys,tmp,state}
cd "$out/ram"
touch gentrix-test-image
cp "$here/init" init;chmod 700 init
cp "$(command -v busybox)" bin/busybox
cp "$(command -v bash)" bin/bash
cp "$(command -v sqlite3)" bin/sqlite3
cp "$keeper" bin/keeper
for exe in bin/*; do
    if [[ $exe == bin/busybox ]];then continue;fi
    while read -r file; do cp -L "$file" "lib/${file##*/}"; done < <(ldd "$exe" | awk '/=> \//{print $3}')
done
cp -L /lib64/ld-linux-x86-64.so.2 lib64/
ln -s bin sbin
mkdir usr
ln -s ../bin usr/bin
ln -s ../lib usr/lib
cd ..
python3 -B "$here/boot.py" "$out"
