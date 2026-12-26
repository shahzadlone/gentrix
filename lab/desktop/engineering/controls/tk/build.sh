#!/bin/bash
set -eu
dst=$1/tk
mkdir -p "$dst"
cp "$(dirname "$0")/desk.py" "$dst/"
cat > "$dst/run" <<'EOF'
#!/bin/bash
set -eu
exec python3 "$(dirname "$0")/desk.py"
EOF
chmod +x "$dst/run"
