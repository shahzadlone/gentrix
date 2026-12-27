#!/bin/bash
# As in specialization/access, share the private Xvfb, Fcitx and speech recorder.
set -euo pipefail
here=$(realpath "$(dirname "$0")")
seat=$here/../semantic/run.sh
export SEMANTIC_ARM=original JWM_MATCH=normal
[[ $(grep -Fc 'python3 "$here/drive.py"' "$seat") == 1 ]]
if (($# == 4)); then set -- "$@" qt egui gpui; fi
exec bash -c "$(sed 's|python3 "$here/drive.py"|python3 "$here/../surface/assist.py"|' "$seat")" "$seat" "$@"
