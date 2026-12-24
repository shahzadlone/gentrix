#!/bin/bash
# One fresh profile per input mode and client. Use an isolated lab account.
set -euo pipefail
umask 077
out=${1:?bash lab/desktop/next/runoff/run.sh NEW_OUTPUT_DIR}
mkdir "$out"
out=$(realpath "$out")
lab=$PWD/lab/desktop
export VK_DRIVER_FILES=${HISTORY_LAVAPIPE:?}
unset TRIAL_IME_OWNER
python3 "$lab/next/qt/prepare.py" "$out/adapter"
export QT_VARIANT=$out/adapter/gentrix-qt
input() {
    if [[ $1 == bare ]]; then
        GENTRIX_BACKEND=xvfb bash "$lab/integrated/measure.sh" "$out/$1-$2" --inputlab "$1" "${@:3}"
    else
        bash "$lab/next/inputlab/run.sh" "$out/$1-$2" "$1" "${@:3}"
    fi
}
for mode in edges bare; do
    TRIAL_QT=$QT_VARIANT TRIAL_IME_OWNER=1 input "$mode" adapted qt electron
    input "$mode" stock qt electron gpui gtk rune
done
# Limit the legacy reader runner to a private PID namespace, too.
mkdir "$out/bin"
export FIELD_ORCA=$(command -v orca)
cat > "$out/bin/orca" <<'END'
#!/bin/sh
exec bwrap --die-with-parent --unshare-pid --ro-bind / / --dev-bind /dev /dev --proc /proc --bind "$HOME" "$HOME" "$FIELD_ORCA" "$@"
END
chmod 700 "$out/bin/orca"
for build in variant-raster variant stock; do
    PATH=$out/bin:$PATH setsid --wait bash "$lab/next/qt/run.sh" reader "$out/again-$build" "$build"
done
python3 "$lab/next/qt/prepare.py" --tab-focus "$out/tab-focus"
for build in variant-raster variant; do
    QT_VARIANT=$out/tab-focus/gentrix-qt PATH=$out/bin:$PATH setsid --wait bash "$lab/next/qt/run.sh" reader "$out/again-tabs-$build" "$build"
done
TRIAL_QT=$out/tab-focus/gentrix-qt input edges tabs qt
unset VK_DRIVER_FILES
GENTRIX_BACKEND=gpu bash "$lab/integrated/measure.sh" "$out/reversed" --endurance --clients rune qt gtk gpui electron
python3 "$lab/next/runoff/collect.py" "$out" "$out/results.json"
