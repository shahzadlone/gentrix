#!/usr/bin/env bash
# Q=QEMU_PREFIX GENTS=RC8 [GUEST_KERNEL=...] bash agentboot/run.sh STAGE ROOT NEWOUT
# Only the stopped lab node, its tool root, request and signed catalog heads
# enter the raw disk. No old sockets, PID files, host mounts, NICs or model.
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
stage=$(realpath -e "${1:?native runtime stage}")
root=$(realpath -e "${2:?stopped disposable node}")
Q=$(realpath -e "${Q:?QEMU prefix}")
GUEST_KERNEL=$(realpath -e "${GUEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}")
export Q GUEST_KERNEL
gents=$(realpath -e "${GENTS:?rc8 CLI}")
sha=edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72
printf '%s  %s\n' "$sha" "$gents" | sha256sum -c -
mkdir -- "${3:?fresh output directory}"
out=$(realpath "$3")
work=$(mktemp -d "$out/agent.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
# Leave the 302 MiB CLI on disk, not duplicated in the initramfs at boot.
cp -L --reflink=auto "$gents" gents
truncate -s 4G state.img
tar --owner=0 --group=0 --numeric-owner -cf - gents -C "$root" node work scope.json request.json \
    --no-recursion alpha beta gamma --recursion {alpha,beta,gamma}/{catalog,service.pem,witness} |
    mke2fs -q -F -t ext4 -d - state.img
mkdir -p ram/{dev,home/node,proc,stage,state,sys,tmp,usr/{bin,lib},work}
cd ram
ln -s usr/bin bin
ln -s usr/bin sbin
ln -s usr/lib lib
ln -s usr/lib lib64
ln -s ../usr/lib stage/lib
cp "$here/init" "$here/guest.py" .
chmod 700 init
cp -L "$(command -v busybox)" usr/bin/busybox
cp -L /usr/bin/{bash,bwrap,python3,timeout} usr/bin/
cp -L "$stage"/{runtime,owner-candidate,decision-owner} stage/
cp -L "$stage"/lib/{libdefra_ffi.so,libghostty-vt.so.1} lib/
cp -L /lib64/ld-linux-x86-64.so.2 lib/
ln -s /state/gents gents
# Stage just the system interpreter's imported standard library (no site or
# user packages). Copy extension dependencies alongside the native clients.
/usr/bin/python3 -ISB - <<'PY'
import sys
sys.path.insert(0, '.')
import guest
from pathlib import Path
import shutil
for module in tuple(sys.modules.values()):
    path = Path(getattr(module, '__file__', '') or '').resolve()
    if path.is_relative_to('/usr/lib'):
        dest = path.relative_to('/')
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, dest)
PY
LD_LIBRARY_PATH="$PWD/usr/lib" ldd usr/bin/{bash,bwrap,python3,timeout} \
    usr/lib/python*/lib-dynload/*.so stage/{runtime,owner-candidate,decision-owner} ../gents >../libs
if grep 'not found' ../libs >&2; then exit 1; fi
while read -r name file; do
    if [[ ! -e lib/$name ]]; then cp -L "$file" "lib/$name"; fi
done < <(awk '$1 !~ /\// && $2 == "=>" && $3 ~ /^\// {print $1, $3}' ../libs)
find . -print0 | cpio --null -o -H newc --owner=0:0 >../boot.cpio
cd ..
/usr/bin/python3 -IBu "$here/boot.py" "$root" "$out" "$sha"
