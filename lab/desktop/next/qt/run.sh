#!/bin/bash
# Use audited upstream session setup on distinct private displays.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
lab=$(realpath "$here/../..")
mode=${1:?reader, load or probe}; out=${2:?new private scratch directory}; shift 2
mkdir "$out"; out=$(realpath "$out")
export QT_LAB=$here QT_DESKTOP=$lab PYTHONPATH="$lab/integrated:$lab:${PYTHONPATH:-}"
export QT_VARIANT=${QT_VARIANT:?absolute path to the variant gentrix-qt}
unset QT_QUICK_BACKEND QSG_RHI_BACKEND
case $mode in
  reader)
    sed -e 's/196/199/g' -e 's|^lab=.*|lab=$QT_DESKTOP|' -e 's|"$src/access.py"|"$QT_LAB/reader.py"|' \
      "$lab/qualification/access/access.sh" > "$out/session.sh"
    bash "$out/session.sh" "$out/run" "$@" ;;
  load|probe)
    export GENTRIX_BACKEND=xvfb
    screen=200
    if [[ $mode == probe ]]; then screen=201; fi
    sed -e "s/^screen=191$/screen=$screen/" -e 's|^src=.*|src=$QT_DESKTOP/integrated|' \
      -e 's|"$src/$driver.py"|"$QT_LAB/pressure.py"|' "$lab/integrated/measure.sh" > "$out/session.sh"
    bash "$out/session.sh" "$out/run" "$mode" "$@" ;;
  *) echo 'choose reader, load or probe' >&2; exit 1 ;;
esac
