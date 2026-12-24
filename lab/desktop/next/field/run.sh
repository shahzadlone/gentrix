#!/bin/bash
# Inputs: integrated trial exports, ACCESS_PREFIX, GHOSTTY_PREFIX, CEF_ROOT and two input protocol XML files.
set -euo pipefail
umask 077
ulimit -c 0
here=$(cd "$(dirname "$0")" && pwd)
q=$(realpath "$here/../../qualification")
xml=$(realpath "${2:?directory containing virtual keyboard and pointer XML}")
[[ -x ${TRIAL_GPUI:?} && -x ${TRIAL_CEF:?} && -x ${TRIAL_OWNER:?} ]] || exit 1
mkdir "${1:?new private directory}"
out=$(realpath "$1")
unset GENTRIX_SCENE GPUI_HEADLESS GPUI_X11_SCALE_FACTOR TRIAL_TEXTURE
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER
export TMPDIR=$out PYTHONDONTWRITEBYTECODE=1
export DBUS_SYSTEM_BUS_ADDRESS=unix:path=$out/no-system PULSE_SERVER=unix:$out/no-pulse PIPEWIRE_REMOTE=no-pipewire
python3 "$q/browser/prepare.py" "$out/variants" "${CEF_ROOT:?}"
bash "$q/display/run.sh" "$out/display" "$xml" gpui
# Orca checks for other instances by UID rather than by session bus.
mkdir "$out/reader"
export FIELD_READER=$(command -v orca)
cat > "$out/reader/orca" <<'END'
#!/bin/sh
exec bwrap --die-with-parent --unshare-pid --ro-bind / / --dev-bind /dev /dev --proc /proc \
    --bind "$HOME" "$HOME" "$FIELD_READER" "$@"
END
chmod 700 "$out/reader/orca"
for name in access access2 access3 review-first; do
    first=0
    if [[ $name == review-first ]]; then first=1; fi
    PATH="$out/reader:$PATH" ACCESS_REVIEW_FIRST=$first bash "$q/access/access.sh" "$out/$name" gpui
done
bash "$q/browser/run.sh" "$out/browser" "$out/variants" gpui
bash "$q/release/measure.sh" "$out" gpui
python3 "$here/collect.py" "$out" "$out/review"
