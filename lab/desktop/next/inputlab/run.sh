#!/bin/bash
# Fresh home, bus, reader, speech dispatcher, dictionaries and workspace per client.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
export INPUT_LAB=$here DESKTOP=$(realpath "$here/../..")
if [[ ${1:-} == --shared ]]; then
    shift
    [[ ${GENTRIX_PRIVATE_DISPLAY:?} == :207 && $DISPLAY == :207 && $GENTRIX_BACKEND == xvfb ]]
    # Inherit only the authenticated Xvfb created by integrated/measure.sh.
    filters=(-e '/^if .*X196/d' -e 's/ XAUTHORITY=.* XDG_SESSION_TYPE=/ XDG_SESSION_TYPE=/' -e '/^touch .*XAUTHORITY/,/^timeout 5 sh/d')
else
    mkdir "${1:?new private directory}"
    filters=()
fi
out=$(realpath "$1"); shift
unset GENTRIX_SCENE GPUI_HEADLESS GPUI_X11_SCALE_FACTOR QT_QUICK_BACKEND QSG_RHI_BACKEND
mkdir "$out/reader"
export FIELD_READER=$(command -v orca)
cat > "$out/reader/orca" <<'END'
#!/bin/sh
exec bwrap --die-with-parent --unshare-pid --ro-bind / / --dev-bind /dev /dev --proc /proc \
    --bind "$HOME" "$HOME" "$FIELD_READER" "$@"
END
chmod 700 "$out/reader/orca"
export PATH="$out/reader:$PATH"
sed "${filters[@]}" -e 's|^lab=.*|lab=$DESKTOP|' -e 's|"$src/access.py"|"$INPUT_LAB/study.py" --session|' \
    "$DESKTOP/qualification/access/access.sh" > "$out/session.sh"
mode=${1:?forward, reverse, boundary, parking, cursor, edges or bare}; shift
case $mode in forward|reverse|boundary|parking|cursor|edges|bare) ;; *) exit 2 ;; esac
if [[ $# == 0 ]]; then set -- electron gtk gpui qt rune; fi
for client; do
    case $client in electron|gpui|gtk|qt|rune) ;; *) exit 2 ;; esac
    bash "$out/session.sh" "$out/$client" "$mode" "$client"
done
