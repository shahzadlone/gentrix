#!/bin/bash
set -eu
exec bash "$(dirname "$0")/../dioxus/variant.sh" "$1" vizia
