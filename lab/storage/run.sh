#!/bin/bash
# Never fill the host filesystem. Mount the bounded failure volume only inside a private namespace.
set -euo pipefail
umask 077
kit=$(realpath "$1")
volume=$(realpath "$2")
fs=$(stat -f -c %T "$volume")
case "$fs" in tmpfs|ramfs) echo 'Use a dedicated local disk directory for the trial.' >&2; exit 2 ;; esac
root=$(mktemp -d "$volume/catalog.XXXXXXXX")
trap 'rm -rf -- "$root"' EXIT
mkdir "$root/quota" "$root/home"
unshare -Urnm --propagation private env -i PATH=/usr/bin HOME="$root/home" TMPDIR="$root" \
    PYTHONPATH="$kit/wheels" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 \
    bash -euc '
        mount -t tmpfs -o size=64m,nosuid,nodev,noexec tmpfs "$1/quota"
        exec python3.14 "$2/trial.py" "$1" "$3" "$4"
    ' trial "$root" "$(realpath "$(dirname "$0")")" "$kit" "$fs"
