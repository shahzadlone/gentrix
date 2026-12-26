#!/bin/bash
# bash run.sh STAGING_ROOT KEEPER NEW_SHORT_DIRECTORY 883|884 [clients...]
set -euo pipefail
here=$(realpath "$(dirname "$0")")
seat=$here/../../semantic/run.sh
# Keep the semantic seat, private bus, recorder and admission rules unchanged.
# bash -c supplies the original $0 so the seat resolves its own dependencies.
export SEMANTIC_ARM=original SEMANTIC_ADMIT=0 SEMANTIC_SLOW=0 JWM_MATCH=class JWM_ON_CLICK=0
if [[ ${ACCESS_STAY:-0} == 1 ]]; then SEMANTIC_ARM=stay; fi
[[ $(grep -Fc 'python3 "$here/drive.py"' "$seat") == 1 ]]
exec bash -c "$(sed -e '/^sample() (/a\    case "$1" in gpui) JWM_MATCH=normal;; floem) JWM_ON_CLICK=stage;; tk) SEMANTIC_ADMIT=1;; esac' \
    -e 's|python3 "$here/drive.py"|python3 "$here/../specialization/access/crossing.py"|' "$seat")" "$seat" "$@"
