#!/bin/bash
# Two machines, disjoint disks, no host shares or route off the point-to-point cable.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
kit=$(realpath -e "${1:?lab/storage/fetch.sh output}")
mkdir "${2:?fresh external test directory}"
out=$(realpath "$2")
export GUEST_KERNEL=${GUEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}
mkdir -p "$out"/ram/{bin,dev,lib64,lib,usr,proc,sys,tmp,state,kit,lab/storage,lab/desktop/{matrix,next,engineering/catalog}}
cd "$out/ram"
touch gentrix-peer-image
# libp2p initializes the system resolver even when all peers use literal IPs.
mkdir etc
printf 'nameserver 127.0.0.1\n' >etc/resolv.conf
printf '127.0.0.1 localhost\n' >etc/hosts
cp "$here/init" init; chmod 700 init
cp "$(command -v busybox)" bin/busybox
cp /usr/bin/python3.14 bin/
cp -L /lib64/ld-linux-x86-64.so.2 lib64/
ln -s bin sbin; ln -s ../bin usr/bin; ln -s ../lib usr/lib
rsync -aL --exclude __pycache__ --exclude site-packages --exclude test /usr/lib/python3.14 lib/
cp -rL "$kit"/{defra.h,libdefra_ffi.so,wheels} kit/
cp "$here"/../../../catalogs.py lab/
cp "$here"/../../../storage/stores.py lab/storage/
for name in matrix next;do cp "$here"/../../$name/report.py lab/desktop/"$name/";done
cp "$here"/../catalog/{peers,workspace}.py "$here/peer.py" lab/desktop/engineering/catalog/
ldd bin/python3.14 lib/python3.14/lib-dynload/*.so kit/*.so kit/wheels/*.so | awk '/=> \//{print $3}' | sort -u | xargs -r cp -Lt lib/
modprobe --show-depends virtio_net | while read -r kind filename rest; do
    [[ $kind == insmod ]] || continue
    dst=/$(basename "${filename%.zst}")
    if [[ $filename == *.zst ]];then zstd -qd -c "$filename" > ".$dst"; else cp "$filename" ".$dst"; fi
    echo "$dst" >>drivers
done
find . -print | cpio -o -H newc --owner=0:0 >../boot.cpio
cd ..
for n in 1 2; do
    truncate -s 256M "node$n.img"
    mke2fs -q -t ext4 -F "node$n.img"
done
python3 -B "$here/pair.py"
