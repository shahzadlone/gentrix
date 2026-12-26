#!/bin/bash
# One fresh private display per experiment. Keep rate comparisons serial.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
work=$(realpath "${1:?private build directory}")
keeper=$(realpath "${2:?keeper executable}")
out=${3:?new output directory}
mkdir "$out"
out=$(realpath "$out")
arms=(stock upstream vendor adapter localpatch refs)
reverse=(refs localpatch adapter vendor upstream stock)
run() {
    local seat=$1 trial=$2 arm=$3
    shift 3
    local clients=(gpui)
    if [[ $arm == refs ]]; then clients=(egui qt); fi
    local file=$out/$arm-$trial
    echo "$arm · $trial"
    LIVE_PATH=$seat bash "$here/../../composition/live/run.sh" "$work/$arm" "$file" "$@" "${clients[@]}" >"$file.log" 2>&1 || {
        tail -15 "$file.log" >&2
        exit 1
    }
}
unset GENTRIX_LIVE_DISPLAY
for arm in "${arms[@]}"; do run gpu forward "$arm" --controls --pictures; done
for arm in "${reverse[@]}"; do run gpu reverse "$arm" --controls --reverse; done
for arm in "${arms[@]}"; do run xvfb software "$arm" --controls; done
for arm in "${arms[@]}"; do
    run gpu pointer "$arm" --controls --interrupt
    run gpu assist "$arm" --controls --interrupt --assist-first --reverse
    run gpu order "$arm" --release-order
    run xvfb keyboard "$arm" --traversal
done
for arm in stock upstream vendor refs; do
    run gpu live "$arm" --accept "$keeper"
done
