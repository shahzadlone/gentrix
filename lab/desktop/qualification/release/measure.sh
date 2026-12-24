#!/bin/bash
# Run with the integrated build variables, plus CEF_ROOT and GHOSTTY_PREFIX.
# Pass gpui as argument 2 for a separate, fresh GPUI result under the temporary parent.
set -euo pipefail
umask 077
ulimit -c 0
here=$(cd "$(dirname "$0")" && pwd)
desktop=$(realpath "$here/../..")
mkdir -p "${1:?pass a disposable temporary parent}"
if [[ ${2:-} == gpui ]]; then
    result="$(realpath "$1")/gpui-release.json"
    [[ ! -e $result ]] || exit 1
    : "${TRIAL_GPUI:?}"
elif [[ $# != 1 ]]; then
    exit 2
fi
scratch=$(mktemp -d "$(realpath "$1")/package.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
export TMPDIR=$scratch
cd "$scratch"
mkdir bin A B home
if [[ ${2:-} == gpui ]]; then
    python3 "$desktop/next/field/licenses.py" "$scratch/notices"
fi
ln -s "$(realpath "$(command -v codex)")" bin/codex
cc -std=gnu11 -O2 -I"$GHOSTTY_PREFIX/include" -c "$desktop/terminal/grid.c" "$desktop/integrated/responses.c"
for rev in A B; do
    if [[ $rev == B ]]; then
        sed 's/vt_open(COLS, ROWS, 10_000)/vt_open(COLS, ROWS, 20_000)/;s/"gentrix \$ "/format!("pane {}: gentrix $ ", index + 1)/' "$desktop/integrated/owner.rs" > owner.rs
    else
        cp "$desktop/integrated/owner.rs" owner.rs
    fi
    rustc --edition 2024 -O -C strip=symbols owner.rs -C link-arg=grid.o -C link-arg=responses.o \
        -L "native=$GHOSTTY_PREFIX/lib" -l ghostty-vt -o "$rev/owner"
done
c++ -std=c++20 -x c++ - -o versions $(pkg-config --cflags --libs Qt6WebEngineCore) <<'CPP'
#include <QtWebEngineCore/qtwebenginecoreglobal.h>
#include <iostream>
int main() {
    std::cout << qWebEngineChromiumVersion() << ' ' << qWebEngineChromiumSecurityPatchVersion();
}
CPP
# No inherited host desktop, Python imports, library overrides or model settings.
# Only the private loopback link exists. Drop namespace capabilities before X or apps.
env -i PATH="$scratch/bin:$(dirname "$(command -v Xvfb)"):$(dirname "$(command -v xauth)"):/usr/bin:/bin" \
    HOME="$scratch/home" TMPDIR="$scratch" XDG_RUNTIME_DIR="$scratch" XAUTHORITY="$scratch/auth" \
    GPUI_RESULT="${result:-}" TRIAL_GPUI="${TRIAL_GPUI:-}" \
    ${VK_DRIVER_FILES:+VK_DRIVER_FILES="$VK_DRIVER_FILES"} GPUI_DRIVER_LIB="${GPUI_DRIVER_LIB:-}" \
    DISPLAY=:198 XDG_SESSION_TYPE=x11 GSETTINGS_BACKEND=memory DBUS_SYSTEM_BUS_ADDRESS="unix:path=$scratch/absent" \
    LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only PYTHONDONTWRITEBYTECODE=1 \
    unshare -Un --map-current-user --keep-caps bash -ec '
        ip link set lo up
        exec setpriv --bounding-set=-all --inh-caps=-all --ambient-caps=-all bash "$@"
    ' bash "$here/offline.sh" "$desktop" "$here" "$GHOSTTY_PREFIX" "$TRIAL_QT" "${TRIAL_ELECTRON:-}" "${TRIAL_RUNE:-}" "$TRIAL_CEF" "${CEF_ROOT:?}"
