#!/bin/bash
# A/B control: register actual DOM composition listeners. Do not change the measured baseline.
set -euo pipefail
umask 077
src=$(cd "$(dirname "$0")" && pwd)
mkdir "${1:?new private comparison directory}"
trial=$(realpath "$1")
# Keep the same commit function, shared textarea, session routing and input listener.
TRIAL_IME_OWNER=listeners bash "$src/access.sh" "$trial/comparison" electron
python3 - "$trial/comparison/results.json" <<'PY'
import json, sys
from pathlib import Path
r, = json.loads(Path(sys.argv[1]).read_text())
print('At selection:', r['final_agent'], r['final_vim'], 'After switching:', r['after_z'])
assert r['final_agent'].rstrip().endswith('map马')
assert r['final_vim'].rstrip().endswith('x好')
assert r['after_z']['agent'] == r['final_agent']
assert r['after_z']['vim'].replace(' ', '').endswith('x好z')
PY
