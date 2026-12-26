#!/bin/bash
# Run with lab/storage/fetch.sh's pinned kit and a private directory on local disk.
set -euo pipefail
umask 077
kit=$(realpath "$1")
volume=$(realpath "$2")
fs=$(stat -f -c %T "$volume")
case "$fs" in tmpfs|ramfs) echo 'Use a disk-backed scratch directory' >&2; exit 2 ;; esac
root=$(mktemp -d "$volume/workspaces.XXXXXXXX")
trap 'rm -rf -- "$root"' EXIT
mkdir "$root/home"
unshare -Urn env -i PATH=/usr/bin HOME="$root/home" TMPDIR="$root" \
    PYTHONPATH="$kit/wheels" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    bash -euc 'ip link set lo up; exec python3.14 "$1/measure.py" "${@:2}"' \
    workspace "$(realpath "$(dirname "$0")")" "$root" "$kit" "$fs" "${@:3}"
