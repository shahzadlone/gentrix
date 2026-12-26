#!/bin/bash
# Linux x86-64, CPython 3.14 and lab/storage/fetch.sh's pinned kit. Private disk and loopback.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
kit=$(realpath -e "${1:?DefraDB.rs kit}")
keeper=$(realpath -e "${2:?keeper executable}")
volume=$(realpath -e "${3:?local disk scratch parent}")
fs=$(stat -f -c %T "$volume")
case "$fs" in tmpfs|ramfs) echo 'Use disk-backed scratch' >&2; exit 2 ;; esac
work=$(mktemp -d "$volume/compact.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/home"
case "${4:-trace}" in
    trace) runner=("$here/collect.py" "$work" "$kit" "$keeper" "$fs") ;;
    scale) runner=("$here/scale.py" measure "$work" "$kit" "$fs") ;;
    *) echo 'Select trace or scale' >&2; exit 2 ;;
esac
unshare -Urn env -i PATH=/usr/bin HOME="$work/home" TMPDIR="$work" \
    PYTHONPATH="$kit/wheels" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 \
    bash -euc 'ip link set lo up; exec python3.14 -B "$@"' compaction "${runner[@]}"
