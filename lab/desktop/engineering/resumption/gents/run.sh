#!/usr/bin/env bash
# run.sh WORKBENCH_BUILD RC8_CLI LLAMA_TAR_GZ QWEN_GGUF SCRATCH NEW_OUTPUT
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
bin=$(realpath "${1:?workbench build}")
gents=$(realpath "${2:?rc8 CLI}")
archive=$(realpath "${3:?llama.cpp b13740}")
model=$(realpath "${4:?Qwen2.5 0.5B Instruct Q4_K_M}")
work=$(mktemp -d "$(realpath "${5:?short scratch}")/gc.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir "${6:?new output}" "$6/images"
out=$(realpath "$6")
vt=$(realpath "${GHOSTTY_PREFIX:?staged usr}")
kit=$(realpath "${DEFRA_KIT:?DefraDB kit}")
src="$here/../../../../workbench"
cd "$work"
sha256sum -c - <<SUM
edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72  $gents
355228a8c582418ab85c38b286445d707b5067ad8a77f37fa129b237f1ea41d8  $archive
74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db  $model
SUM
mkdir ll
tar xzf "$archive" --strip-components=1 -C ll
patch --fuzz=0 -o window.cpp "$src/window.cpp" <"$here/window.patch"
c++ -std=c++17 -O1 -fPIC -Wall -Wextra -I"$src" -I"$here" window.cpp \
    $(pkg-config --cflags --libs Qt6Widgets Qt6Network) -o chat-window
unshare -Ucn --keep-caps -- sh -ec '
    ip link set lo up
    exec setpriv --ambient-caps=-all --inh-caps=-all "$@"
' isolated env -i HOME="$work" XDG_RUNTIME_DIR="$work" TMPDIR="$work" LANG=C.UTF-8 \
    PATH="$vt/bin:$PATH" LD_LIBRARY_PATH="$kit:$vt/lib" \
    PYTHONPATH="$vt/lib/python3.14/site-packages" PYTHONDONTWRITEBYTECODE=1 \
    DBUS_SYSTEM_BUS_ADDRESS="unix:path=$work/no-system" GSETTINGS_BACKEND=memory \
    LIBGL_ALWAYS_SOFTWARE=1 dbus-run-session --config-file="$here/../../../session.conf" -- \
    python3 -Bu "$here/trial.py" "$bin" "$gents" "$model" "$work" "$out"
