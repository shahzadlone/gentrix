#!/bin/bash
# Run from this directory. All generated source trees, homes, displays and logs are private.
set -euo pipefail
umask 077
mkdir "${1:?new private directory}"
out=$(realpath "$1")
python3 prepare.py --original-gate "$out/lines"
python3 prepare.py "$out/fixed"
python3 trace.py "$out/trace" "${TRIAL_GPUI:?path to integrated release build}"
export QT_VARIANT=$out/lines/gentrix-qt
for build in stock variant-raster gpui; do
  setsid --wait bash run.sh reader "$out/$build" "$build"
done
TRIAL_GPUI=$out/trace/input-trace setsid --wait bash run.sh reader "$out/gpui-trace" gpui
bash run.sh load "$out/load" stock variant-raster variant stock-raster stock-raster variant variant-raster stock
bash run.sh probe "$out/probe" stock variant-raster stock-raster variant
bash run.sh load "$out/gpui-load" gpui gpui
bash run.sh probe "$out/aligned-gpui" gpui
export QT_VARIANT=$out/fixed/gentrix-qt
setsid --wait bash run.sh reader "$out/final-reader" variant-raster
bash run.sh load "$out/fixed-load" variant-raster variant-raster
bash run.sh probe "$out/fixed-probe" variant-raster variant
python3 collect.py "$out" "$out/export"
