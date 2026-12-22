#!/bin/bash
# A/B control: register actual DOM composition listeners. Do not change the measured baseline.
set -euo pipefail
umask 077
src=$(cd "$(dirname "$0")" && pwd)
mkdir "${1:?new private comparison directory}"
trial=$(realpath "$1")
app=$trial/lab/desktop/integrated/electron
mkdir -p "$(dirname "$app")" "$trial/design/marks"
cp -r "$src/../../integrated/electron" "$app"
cp "$src/../../../../design/marks/weave.svg" "$trial/design/marks/"
# Keep the same commit function, shared textarea, session routing and input listener.
sed -i -e "s/input.oncompositionstart = () => input.classList.add('composing');/input.addEventListener('compositionstart', () => input.classList.add('composing'));/" \
       -e "/input.oncompositionend = () => {/,/^  };/ { s/input.oncompositionend = () => {/input.addEventListener('compositionend', () => {/; s/^  };/  });/; }" "$app/preload.cjs"
grep -q "addEventListener('compositionend'" "$app/preload.cjs"
export BASE_ELECTRON=${TRIAL_ELECTRON:?} COMPARISON_MAIN=$app/main.cjs
cat > "$trial/launch" <<'END'
#!/bin/bash
set -eu
exec "$BASE_ELECTRON" "${@:1:$#-1}" "$COMPARISON_MAIN"
END
chmod +x "$trial/launch"
TRIAL_ELECTRON=$trial/launch bash "$src/access.sh" "$trial/comparison" electron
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
