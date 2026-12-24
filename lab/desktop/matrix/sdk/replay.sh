#!/bin/bash
# Linux, Bun, Firefox, iproute2 and unprivileged user namespaces. JSON on stdout.
set -euo pipefail
umask 077
src=$(realpath "$(dirname "$0")")
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
export PI_REV=79ebc061f9777c9253bdb07da4dff97832f118f2
archive=${PI_ARCHIVE:-$t/pi.tgz}
if [[ -z ${PI_ARCHIVE:-} ]]; then
    curl -fsSL "https://codeload.github.com/earendil-works/pi/tar.gz/$PI_REV" -o "$archive"
fi
echo "dc77e6ae2abf5498059a2bdcfbc2631d2fa4ca3968f4664eedd11b86093dfe32  $archive" | sha256sum -c --quiet
tar -xzf "$archive" -C "$t" --strip-components=1 "pi-$PI_REV"/{apps/roam/{plugins/host-bridge/spec,src/api/v1/shared/check-value.ts,test/check-value.ts},packages/{schema/src,chord/src/contracts}}
cp "$src/"{surface,roam,browser,experiment}.ts "$src/../../wide/gents/sessions.json" "$t/"
cd "$t"
ln -s apps/roam/plugins/host-bridge/spec spec
# Use the same narrow API entry and validators as Pi's own stand-in builder.
cat >tsconfig.json <<'JSON'
{"compilerOptions":{"paths":{
  "@earendil-works/pi-roam/v1":["./spec/fixture/shim-v1.ts"],
  "@earendil-works/chord":["./packages/chord/src/contracts/schema.ts"],
  "@earendil-works/pi-schema":["./packages/schema/src/index.ts"]
}}}
JSON
if [[ -n ${SDK_BUNDLE:-} ]]; then
    [[ $SDK_BUNDLE = /* ]] || { echo 'SDK_BUNDLE must be absolute' >&2; exit 2; }
    mkdir -p "$SDK_BUNDLE"
    bun build roam.ts --target=browser --format=esm --outfile "$SDK_BUNDLE/roam.js" >&2
    bun build surface.ts --target=node --format=cjs --outfile "$SDK_BUNDLE/surface.cjs" >&2
    cp spec/fixture/stand-in.{js,html} "$SDK_BUNDLE/"
fi
mkdir home profile run
unset DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS XAUTHORITY
export HOME=$t/home XDG_RUNTIME_DIR=$t/run
# No route off the host; two private loopback origins and a fresh browser profile.
unshare -Urnpf --kill-child --mount-proc bash -ec '
    ip link set lo up
    bun build browser.ts --target=browser --outfile browser.js >&2
    bun --no-install experiment.ts
'
