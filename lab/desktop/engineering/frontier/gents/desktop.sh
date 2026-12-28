#!/usr/bin/env bash
# Run the vendor package, not a project build. The only seat exposed is nested.
set -euo pipefail
stage=$1 seat=$2 display=$3
uid=$(id -u)
gid=$(id -g)
printf 'guest:x:%s:%s:Guest:/home/guest:/bin/sh\n' "$uid" "$gid" >"$seat/passwd"
printf 'guest:x:%s:\n' "$gid" >"$seat/group"
printf '127.0.0.1 localhost\n::1 localhost\n' >"$seat/hosts"
exec bwrap --unshare-all --die-with-parent --new-session --clearenv \
    --overlay-src /usr --overlay-src "$stage/deps/usr" --overlay-src "$stage/pkg/usr" --ro-overlay /usr \
    --symlink usr/bin /bin --symlink usr/bin /sbin --symlink usr/lib /lib --symlink usr/lib /lib64 \
    --proc /proc --dev /dev --tmpfs /tmp --tmpfs /run --tmpfs /home \
    --perms 0700 --dir /home/guest --perms 0700 --dir /run/guest \
    --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/dbus-1 /etc/dbus-1 \
    --ro-bind "$seat/passwd" /etc/passwd --ro-bind "$seat/group" /etc/group --ro-bind "$seat/hosts" /etc/hosts \
    --ro-bind "$seat/auth" /run/auth \
    --ro-bind "/tmp/.X11-unix/X${display#:}" "/tmp/.X11-unix/X${display#:}" \
    --setenv PATH /usr/bin --setenv LANG C.UTF-8 --setenv HOME /home/guest --setenv USER guest \
    --setenv XDG_RUNTIME_DIR /run/guest --setenv DISPLAY "$display" --setenv XAUTHORITY /run/auth \
    --setenv GDK_BACKEND x11 --setenv LIBGL_ALWAYS_SOFTWARE 1 --setenv WEBKIT_DISABLE_DMABUF_RENDERER 1 \
    --chdir /home/guest bash -ec '
        if [[ $1 == foreground ]]; then
            gents init --home /home/guest/node --node-name ridges --engineer \
                --tool-package minimal --no-default-packs >/tmp/init.log 2>&1
            gents runtime server --home /home/guest/node --http-addr 127.0.0.1 --http-port 9999 \
                --p2p-transport none --tool-ceiling meta-only --bash-mode off --store-memory desktop \
                >/tmp/server.log 2>&1 &
            timeout 8 bash -ec "until ss -Hntl4 | grep -q 127.0.0.1:9999; do sleep 0.1; done"
        fi
        exec dbus-run-session -- gents-desktop-tauri
    ' guest "${4:-foreground}"
