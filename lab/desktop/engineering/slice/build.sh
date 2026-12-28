#!/usr/bin/env bash
# build.sh NEW_STAGE [VT_ARCHIVE_DIRECTORY]
set -euo pipefail
umask 077
here=$(realpath "$(dirname "$0")")
lab=$(realpath "$here/../../..")
mkdir "${1:?new private stage}"
stage=$(realpath "$1")
mkdir "$stage/keeper-kit" "$stage/decision" "$stage/decision/src"
cp "$lab/workbench/"{Cargo.lock,Cargo.toml} "$stage/decision/"
cp "$here/main.rs" "$stage/decision/src/"
bash "$here/../ownership/receipt/build.sh" "$stage/ledger" & ledger=$!
bash "$here/../ownership/terminal/build.sh" "$stage/keeper-kit" "${2:-}" & keeper=$!
(
    cd "$stage/decision"
    cargo build --release --locked --target-dir "$stage/target"
    cp "$stage/target/release/gentrix-workbench" "$stage/decision-owner"
    c++ -std=c++20 -fPIC -O2 -Wall -Wextra -Werror "$here/window.cpp" -o "$stage/window" \
        $(pkg-config --cflags --libs Qt6Widgets Qt6Network)
) & clients=$!
failed=0
for job in "$ledger" "$keeper" "$clients"; do wait "$job" || failed=1; done
(( failed == 0 ))
ln -s keeper-kit/owner-candidate "$stage/owner-candidate"
