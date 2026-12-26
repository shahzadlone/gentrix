#!/bin/bash
# One real X server per candidate, each with its own Xauthority, HOME and runtime.
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
mkdir "${3:?fresh output}"
out=$(realpath "$3")
build=$(realpath "$1"); keeper=$(realpath "$2")
read -ra clients <<<"$(cd "$here" && python3 -B -c 'from launch import HOSTS; print(*HOSTS)')"
[[ ${#clients[@]} == 16 ]]
for i in "${!clients[@]}"; do
    n=${clients[$i]}
    (export GENTRIX_LIVE_DISPLAY=$((850+i)) LIVE_PATH=xvfb
     if timeout --kill-after=10s "$((${4:-32400}+180))" bash "$here/../../composition/live/run.sh" "$build" "$out/$n" --marathon "$keeper" "$n" "${4:-32400}" "${5:-180}" >"$out/$n.log" 2>&1; then
         echo "Complete: $n"
     else
         echo "Interrupted: $n"; tail -18 "$out/$n.log"; exit 1
     fi) &
    pids[$i]=$!
    # Separate adjacent startup and presentation bursts on the shared host.
    if (( ${4:-32400} > 180 )); then sleep 4; fi
done
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
exit "$failed"
