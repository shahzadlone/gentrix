#!/bin/bash
# Keep subtests isolated. A missed input is data, not permission to rerun until green.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
base=$(realpath "${1:?controls/build.sh output}")
mkdir "${2:?new directory}"
out=$(realpath "$2")
failed=0
trial() {
    local route=$1 cohort=$2 mode=$3 screen=755
    shift 3
    if [[ $route == xvfb ]]; then screen=845; fi
    echo "Begin $cohort"
    if ! GENTRIX_LIVE_DISPLAY=$screen LIVE_PATH=$route bash "$here/../../composition/live/run.sh" \
        "$base" "$out/$cohort" "--$mode" "$@" >"$out/$cohort.log" 2>&1; then
        echo "Incomplete $cohort, see $out/$cohort.log" >&2
        failed=1
    fi
    if [[ -s $out/$cohort/results.json ]]; then
        echo "Recorded $cohort"
    else
        echo "No samples for $cohort" >&2
        failed=1
    fi
}
trial gpu forward controls --pictures
trial gpu reverse controls --reverse
trial gpu keys controls --pulse
trial gpu windows crowd
trial gpu opposite crowd --reverse
trial gpu held crowd --hold-setup
trial gpu heldReverse crowd --hold-setup --reverse
trial xvfb software controls
trial xvfb actions controls --access
trial gpu cpuRune controls --pulse --cpu-rune rune
exit "$failed"
