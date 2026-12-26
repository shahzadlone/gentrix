#!/bin/bash
set -eu
exec bash "$(dirname "$0")/../dioxus/build.sh" "$1" vizia
