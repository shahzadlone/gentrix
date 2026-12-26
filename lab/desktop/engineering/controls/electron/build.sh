#!/bin/bash
set -eu
src=$(dirname "$0")
dst=$1/electron
mkdir -p "$dst"
cp "$src"/{main.cjs,index.html,style.css,desk.js} "$dst/"
cat > "$dst/run" <<'EOF'
#!/bin/bash
set -eu
flags=(--ozone-platform=x11)
if [[ -n ${TRIAL_PICK_AX:-} ]]; then flags+=(--force-renderer-accessibility); fi
exec "${TRIAL_ELECTRON:?}" "${flags[@]}" "$(dirname "$0")/main.cjs"
EOF
chmod +x "$dst/run"
