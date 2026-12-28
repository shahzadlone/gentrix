#!/usr/bin/env bash
# A private, disposable workspace. It does not read the user's shell profile.
set -euo pipefail
umask 077
bin=$(realpath "${1:?build directory}")
root=${2:?new or existing workbench directory}
mode=${3:-open}
export LD_LIBRARY_PATH="${DEFRA_KIT:?path to verified kit}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
if [[ ! -e "$root" && $mode == open ]]; then
    mkdir -m 700 "$root"
    mkdir "$root/home" "$root/peer"
    cat >"$root/home/routes.csv" <<'CSV'
Trail,Region,Distance km,Status
Skyline,Rainier,8.9,Open
Maple Pass,Cascades,11.9,Check snow
Cascade Pass,Cascades,12.0,Open
Tolmie Peak,Rainier,9.0,Open
Rialto,Olympic,5.3,Check tides
CSV
    printf '%s\n' '{"project":"Ridgeline","units":"km","data":{"reviewed":true,"version":3}}' >"$root/home/survey.json"
    printf '%s\n' 'Peer is a second directory, not a remote computer.' >"$root/peer/notes.txt"
    ready=$("$bin/gentrix-keeper-lab" -d "$root" start)
    read -r _ epoch _ <<<"$ready"
    printf '%s\n' "$epoch" >"$root/epoch"
fi
root=$(realpath "$root")
epoch=$(cat "$root/epoch")
case "$mode" in
    open)
        # The window may come and go. Reconnect to a live coordinator; never
        # create a replacement shell when an old catalog or socket is found.
        if ! "$bin/gentrix-workbench" "$root" call '{"op":"state"}' >/dev/null 2>&1; then
            coproc OWNER { exec setsid "$bin/gentrix-workbench" "$root" serve "$epoch" "$bin/panes" </dev/null; }
            read -rt 12 -u "${OWNER[0]}" ready
            [[ $ready == "ready $epoch" ]]
        fi
        printf 'Closing the window leaves the job alive. Reopen with the same command.\nEnd the disposable session: bash %q %q %q stop\n' "$0" "$bin" "$root"
        exec "$bin/window" "$root/workspace" ;;
    stop)
        read -rp 'End this shell and its running jobs? Type END: ' answer
        [[ $answer == END ]]
        if [[ -S $root/workspace ]]; then
            "$bin/gentrix-workbench" "$root" call "{\"op\":\"shutdown\",\"owner\":\"$epoch\"}" || echo 'Coordinator unreachable; stopping only the pinned keeper.' >&2
        fi
        "$bin/gentrix-keeper-lab" -d "$root" stop "$epoch" ;;
    *) echo 'Use open or stop' >&2; exit 2 ;;
esac
