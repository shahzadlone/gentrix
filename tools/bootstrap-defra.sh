#!/usr/bin/env bash
# DefraDB.rs v0.20.0 lean, Linux x86-64 only. No global install or runtime fetch.
set -euo pipefail
umask 077
[[ $(uname -sm) == 'Linux x86_64' ]] || { echo 'Expected Linux x86-64' >&2; exit 1; }
cd -- "$(dirname -- "$0")/.."
mkdir -p target/native
cd target/native

verify() (
    cd -- "$1"
    sha256sum --check --strict <<'PINS'
d56b613f43ccec406e4b19187eb3643f10dee0a446bd352d1f3e8b155b256381  defra.h
64ee011709b74e688352456a0ebf6f2ac28b0f6b110ca9e101fb7393ea1cd934  libdefra_ffi.so
PINS
)

if [[ -e defra ]]; then
    verify defra
    exit 0
fi
stage=$(mktemp -d defra.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
(
    cd -- "$stage"
    curl -fsSL --proto '=https' -o release.tgz \
        https://github.com/sourcenetwork/defradb.rs/releases/download/v0.20.0/defra-ffi-lean_v0.20.0_linux_amd64.tar.gz
    echo '313ce4e0b69e95ccb9d18262065a8df056db7ab5d1001a859eb14cb6e08fd6b4  release.tgz' | sha256sum --check --strict
    tar xzf release.tgz defra.h libdefra_ffi.so
    rm release.tgz
)
verify "$stage"
mv -T -- "$stage" defra
