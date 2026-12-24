#!/bin/bash
# Linux x86-64, CPython 3.14. Stage into a new private directory, never into the checkout.
set -euo pipefail
umask 077
mkdir -- "$1"
cd -- "$1"
fetch() {
    curl -fsSL "$1" -o "$2"
    printf '%s  %s\n' "$3" "$2" | sha256sum -c -
}
base=https://github.com/sourcenetwork/defradb.rs/releases/download
fetch "$base/v0.20.0/defra-ffi-lean_v0.20.0_linux_amd64.tar.gz" release.tgz \
    313ce4e0b69e95ccb9d18262065a8df056db7ab5d1001a859eb14cb6e08fd6b4
fetch "$base/v0.19.0/defra-ffi_v0.19.0_linux_amd64.tar.gz" old.tgz \
    a4fae30a11ce8344721e430aa27759c02bca3819209f572f00504c4ce95a73a4
fetch https://www.sqlite.org/2026/sqlite-tools-linux-x64-3530200.zip sqlite-old.zip \
    2f62c60114200212cd2e68520f012f292dce405eb3b5568b3c37d66f759f2b21
mkdir old wheels
tar xzf release.tgz defra.h libdefra_ffi.so
tar xzf old.tgz -C old defra.h libdefra_ffi.so
unzip -j sqlite-old.zip sqlite3
cat > requirements.txt <<'PINS'
cffi==2.0.0 --hash=sha256:afb8db5439b81cf9c9d0c80404b60c3cc9c3add93e114dcae767f1477cb53775
pycparser==2.23 --hash=sha256:e5c6e8d3fbad53479cab09ac03729e0a9faf2bee3db8208a550daf5af81a5934
PINS
uv pip install --python /usr/bin/python3.14 --only-binary :all: --target wheels --require-hashes -r requirements.txt
