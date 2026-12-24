#!/bin/bash
# From the checkout root after the prerequisites in research/desktop-trial.md.
# New paths only; do not point displays or profiles at an interactive session.
set -euo pipefail
umask 077
lab=$PWD/lab/desktop/wide
t=${1:?new output directory}
mkdir "$t"
t=$(realpath "$t")
: "${IMGUI_ROOT:?}" "${GENTS_ROOT:?}" "${GENTRIX_WESTON_SOCKET:?}" "${WIDE_GL_SOCKET:?}"
: "${TRIAL_ELECTRON:?}" "${TRIAL_OWNER:?}" "${TRIAL_BAY:?}" "${HISTORY_LAVAPIPE:?}"
: "${TRIAL_QT:?}" "${TRIAL_GPUI:?}" "${TRIAL_RUNE:?}" "${TRIAL_GTK:?}" "${TRIAL_CEF:?}"
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1 WINIT_X11_SCALE_FACTOR=1
mkdir "$t/chat" "$t/raw" "$t/pair" "$t/control" "$t/inside" "$t/sustained"
cp "$lab/gents/"{build.ts,bun.lock,package.json,pane.jsx,shell.html,surface.css,sessions.json} "$t/chat/"
(cd "$t/chat" && bun install --frozen-lockfile --ignore-scripts && bun run build)
export GENTRIX_CHAT=$t/chat/dist
bash "$lab/build.sh" "$t/dev"
WIDE_PROFILE=release CARGO_PROFILE_RELEASE_OPT_LEVEL=2 bash "$lab/build.sh" "$t/opt"
run=$lab/run.sh
for path in gpu xvfb; do
    # Repeat-input control for the private X server; published exploratory timing
    # exceptions are detailed in the methods. No retry or substitution on failure.
    GENTRIX_KEY_HOLD_MS=12 CASES='selection inspect remote relocation' bash "$run" "$t/dev" "$t/raw/$path" "$path"
    GENTRIX_WESTON_SOCKET=$WIDE_GL_SOCKET CASES=mixed bash "$run" "$t/dev" "$t/pair/$path" "$path"
    for keep in 0 1; do
        GENTRIX_DRAFT_HOST=$keep CASES=wide bash "$run" "$t/dev" "$t/control/$path-$keep" "$path"
    done
    RATE_ROUNDS=2 bash "$run" "$t/opt" "$t/pressure-$path" "$path"
    mkdir "$t/inside/$path"
    for host in qt electron gtk gpui rune; do
        (if [[ $path == xvfb ]]; then export VK_DRIVER_FILES=$HISTORY_LAVAPIPE; else unset VK_DRIVER_FILES; fi
         export GENTRIX_PRESENTERS=$host GENTRIX_BACKEND=$path
         measure=$lab/../integrated/measure.sh
         bash "$measure" "$t/inside/$path/$host" --wide --inside
         bash "$measure" "$t/sustained/$path-$host" --endurance --clients "$host"
         bash "$measure" "$t/sustained/$path-fault-$host" --resilience --clients "$host")
    done
done
# For the overnight run set SOAK_SECONDS=28800 SOAK_INTERVAL=120.
SOAK_SECONDS=${SOAK_SECONDS:-30} SOAK_INTERVAL=${SOAK_INTERVAL:-10} bash "$run" "$t/dev" "$t/resident" xvfb
# Review traces before publishing. collect.py updates the comparison inputs.
python3 "$lab/collect.py" "$t/raw" "$t/pair" "$t/control" "$t/resident/samples.jsonl" "$t/inside" "$t/sustained" \
    --gpu "$t/pressure-gpu" --xvfb "$t/pressure-xvfb"
