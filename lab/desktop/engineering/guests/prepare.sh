#!/bin/bash
# Linux x86-64. Downloads tools only, never runs the apps in this environment.
set -euo pipefail
umask 077
mkdir "${1:?new external runtime directory}"
cd "$1"
export HOME=$PWD/build-home
mkdir "$HOME"
bun add --ignore-scripts --exact @earendil-works/pi-roam@1.11.0 node-linux-x64@26.15.1
printf 'guest:x:%s:%s:Guest:/tmp:/usr/bin/bash\n' "$(id -u)" "$(id -g)" >passwd
curl -qfsSL https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-x86_64-unknown-linux-gnu.tar.gz -o cli.tgz
echo 'c2676f721bd4509602c80f49c2070874ac6f796fb48741cd0ca9eae25307b86f  cli.tgz' | sha256sum -c
tar xzf cli.tgz --strip-components=1
rm cli.tgz
