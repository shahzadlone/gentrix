#!/bin/bash
# Requires the integrated trial binaries and paths plus a private Fcitx prefix.
set -euo pipefail
umask 077
ulimit -c 0
src=$(cd "$(dirname "$0")" && pwd)
lab=$(realpath "$src/../..")
root=$(realpath "${ACCESS_PREFIX:?point to extracted usr with Fcitx, Chinese addons, libime and Qt/GTK plugins}")
export ACCESS_PREFIX=$root
mkdir "${1:?give a new private scratch directory}"
out=$(realpath "$1"); shift
if [[ -e /tmp/.X11-unix/X196 || -e /tmp/.X196-lock ]]; then echo 'Display :196 occupied' >&2; exit 1; fi
unset WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS AT_SPI_BUS_ADDRESS SESSION_MANAGER \
 XDG_CACHE_HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME QT_SCALE_FACTOR QT_SCREEN_SCALE_FACTORS \
 QT_AUTO_SCREEN_SCALE_FACTOR TRIAL_TEXTURE GTK_MODULES QT_IM_MODULES XDG_CURRENT_DESKTOP
export HOME=$out TMPDIR=$out XDG_RUNTIME_DIR=$out XAUTHORITY=$out/auth DISPLAY=:196 XDG_SESSION_TYPE=x11
export LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 GSETTINGS_BACKEND=memory PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$lab/integrated:$lab:${PYTHONPATH:-}" LIBGL_ALWAYS_SOFTWARE=1 RUNE_CPU_FIRST=only
export DBUS_SYSTEM_BUS_ADDRESS=unix:path=$out/no-system PULSE_SERVER=unix:$out/no-pulse PIPEWIRE_REMOTE=no-pipewire
export ALSA_CONFIG_PATH=$out/alsa.conf SPEECHD_ADDRESS=unix_socket:$out/speech.sock SPEECHD_CMD=/bin/false
printf 'pcm.null { type null }\npcm.!default { type null }\n' > "$ALSA_CONFIG_PATH"
mkdir -p "$out/.config/speech-dispatcher/modules" "$out/.config/fcitx5" "$out/speechlog"
cp /etc/speech-dispatcher/modules/espeak-ng.conf "$out/.config/speech-dispatcher/modules/"
cat > "$out/.config/speech-dispatcher/speechd.conf" <<'END'
DisableAutoSpawn
AudioOutputMethod "alsa"
AudioALSADevice "null"
AddModule "espeak-ng" "sd_espeak-ng" "espeak-ng.conf"
DefaultModule espeak-ng
END
cat > "$out/.config/fcitx5/profile" <<'END'
[Groups/0]
Name=Default
Default Layout=us
DefaultIM=pinyin

[Groups/0/Items/0]
Name=keyboard-us
Layout=

[Groups/0/Items/1]
Name=pinyin
Layout=

[GroupOrder]
0=Default
END
# Desk.attach normally forces the dead-key compose plugin. Replace only this launch setting.
export ACCESS_QT=$TRIAL_QT TRIAL_QT=$out/qt
printf '#!/bin/sh\nexport QT_IM_MODULE=fcitx\nexec "$ACCESS_QT" "$@"\n' > "$TRIAL_QT"
chmod +x "$TRIAL_QT"
export PATH="$root/bin:$PATH" LD_LIBRARY_PATH="$root/lib:${LD_LIBRARY_PATH:-}" QT_PLUGIN_PATH=$root/lib/qt6/plugins
export XMODIFIERS=@im=fcitx GTK_IM_MODULE=fcitx GTK_IM_MODULE_FILE=$out/gtk.cache
export GTK_PATH=$root/lib/gtk-4.0 FCITX_ADDON_DIRS=$root/lib/fcitx5 XDG_DATA_DIRS=$root/share:/usr/share
gtk-query-immodules-3.0 "$root"/lib/gtk-3.0/*/immodules/im-fcitx5.so > "$GTK_IM_MODULE_FILE"
touch "$XAUTHORITY"; xauth add :196 . "$(mcookie)"
Xvfb :196 -screen 0 1344x900x24 -auth "$XAUTHORITY" -nolisten tcp -noreset >"$out/server.log" 2>&1 & server=$!
trap 'kill "$server" 2>/dev/null || :; wait "$server" || :' EXIT
timeout 5 sh -c 'until xdpyinfo >/dev/null 2>&1; do sleep .04; done'
dbus-run-session --config-file="$lab/session.conf" -- bash -euo pipefail -c '
  cd "$HOME"
  speech-dispatcher -s -t 0 -C "$HOME/.config/speech-dispatcher" -L "$HOME/speechlog" -P "$HOME/speech.pid" -S "$HOME/speech.sock" > speech.log 2>&1 & spd=$!
  # Only Fcitx needs libime dictionaries under the compiled-in /usr/share path.
  mounts=()
  for dir in /usr/share/{X11,xkeyboard-config-2,fonts,fontconfig,locale,icons,mime,glib-2.0}; do
    if [[ -d $dir ]]; then mounts+=(--ro-bind "$dir" "$dir"); fi
  done
  bwrap --die-with-parent --ro-bind / / --bind "$HOME" "$HOME" --tmpfs /usr/share "${mounts[@]}" \
    --ro-bind "$ACCESS_PREFIX/share/libime" /usr/share/libime --ro-bind "$ACCESS_PREFIX/lib/libime" /usr/share/models \
    --setenv LIBIME_MODEL_DIRS /usr/share/models fcitx5 -D --disable cloudpinyin,clipboard,spell,wayland,waylandim,notifications,notificationitem -u classicui > fcitx.log 2>&1 & ime=$!
  trap '\''kill "$ime" "$spd" 2>/dev/null || :; wait "$ime" || :; wait "$spd" || :'\'' EXIT
  gdbus wait --session --timeout 5 org.fcitx.Fcitx5
  python3 "$@"
' access "$src/access.py" "$@"
