#!/bin/bash
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
if [[ -n ${LAB_WAYLAND:-} ]]; then
    export GDK_BACKEND=wayland
else
    export GDK_BACKEND=x11
fi
if [[ -n ${TRIAL_GTK_ROOT:-} ]]; then
    # The sandboxed WebKit subprocesses also need their helpers, libraries and
    # xdg-dbus-proxy under /usr. Mount the packages only in this user namespace.
    exec bwrap --unshare-user --unshare-pid --die-with-parent --ro-bind / / \
        --proc /proc --dev-bind /dev /dev \
        --overlay-src /usr --overlay-src "$TRIAL_GTK_ROOT/usr" --ro-overlay /usr \
        --bind "${TRIAL_DIR:?}" "$TRIAL_DIR" --bind "${XDG_RUNTIME_DIR:?}" "$XDG_RUNTIME_DIR" \
        --setenv TMPDIR "$XDG_RUNTIME_DIR" --unsetenv LD_LIBRARY_PATH --unsetenv PYTHONPATH \
        -- /usr/bin/python3 "$src/studio.py"
fi
exec python3 "$src/studio.py"
