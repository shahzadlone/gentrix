#!/bin/bash
set -eu
dst=$1/swing
mkdir -p "$dst"
javac -encoding UTF-8 -d "$dst" "$(dirname "$0")/Gentrix.java"
cat > "$dst/run" <<'EOF'
#!/bin/bash
set -eu
cp=$(dirname "$0")
args=()
if [[ -n ${GENTRIX_ATK_BRIDGE:-} ]]; then
    cp="$cp:$GENTRIX_ATK_BRIDGE/jvm/java-21-openjdk/lib/java-atk-wrapper.jar"
    args+=("-Djava.library.path=$GENTRIX_ATK_BRIDGE" "-Djavax.accessibility.assistive_technologies=org.GNOME.Accessibility.AtkWrapper")
fi
exec java -Dawt.useSystemAAFontSettings=on "${args[@]}" -cp "$cp" Gentrix
EOF
chmod +x "$dst/run"
