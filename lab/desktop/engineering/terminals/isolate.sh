#!/usr/bin/env bash
# Run a lab command in an ephemeral mount, PID, IPC and network namespace.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
cd "${T:?absolute terminal scratch directory}"
exec bwrap --unshare-all --die-with-parent --clearenv \
    --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 \
    --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
    --proc /proc --dev /dev --tmpfs /tmp --dir /run --dir /work --dir /home/lab \
    --ro-bind root/usr /opt --ro-bind root/usr/lib/lua/5.1 /usr/lib/lua/5.1 \
    --ro-bind tools /tools --ro-bind "$here" /study \
    --setenv HOME /home/lab --setenv PATH /tools:/opt/bin:/usr/bin --setenv SHELL /bin/bash \
    --setenv LD_LIBRARY_PATH /tools:/opt/lib --setenv TERM xterm-256color --setenv LANG C.UTF-8 \
    --setenv PYTHONDONTWRITEBYTECODE 1 --setenv USER lab --setenv LOGNAME lab --chdir /work "$@"
