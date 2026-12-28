#!/usr/bin/env bash
# run.sh STAGE RC8_CLI LLAMA_TAR_GZ QWEN_GGUF NEW_OUTPUT
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
stage=$(realpath "${1:?prepared private stage}")
gents=$(realpath "${2:?rc8 CLI}")
archive=$(realpath "${3:?llama.cpp b13740}")
model=$(realpath "${4:?Qwen2.5 0.5B Instruct Q4_K_M}")
mkdir "${5:?new output directory}" "$5/images"
out=$(realpath "$5")
vt=$(realpath "${GHOSTTY_PREFIX:?staged usr}")
work=$(mktemp -d "$stage/s.XXXX")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
sha256sum -c - <<SUM
edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72  $gents
355228a8c582418ab85c38b286445d707b5067ad8a77f37fa129b237f1ea41d8  $archive
74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db  $model
SUM
mkdir ll node work
tar xzf "$archive" --strip-components=1 -C ll
bash "$here/../frontier/phone/certs.sh" 127.0.0.1 phone
env -i HOME="$work" XDG_RUNTIME_DIR="$work" TMPDIR="$work" LANG=C.UTF-8 PATH="$vt/bin:$PATH" \
    Q="${Q:?QEMU prefix}" IMAGE="$stage/ledger" GUEST_KERNEL="${GUEST_KERNEL:-/usr/lib/modules/$(uname -r)/vmlinuz}" \
    PYTHONPATH="$vt/lib/python3.14/site-packages" PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-}" \
    NODE_EXTRA_CA_CERTS="$work/root.pem" unshare -Ucn --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
' isolated "${PHONE_PYTHON:?Playwright Python}" -Bu "$here/walk.py" "$stage" "$gents" "$model" "$vt" "$out"
