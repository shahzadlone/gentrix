#!/bin/bash
# Source from the checkout root. Put all build products outside the repository.
: "${TRIAL_ELECTRON:?absolute path to Electron}" "${CARGO_TARGET_DIR:?absolute Cargo output directory}"
export GDK_BACKEND=x11 GDK_SCALE=1 GDK_DPI_SCALE=1
export TRIAL_PICK_GPUI=$CARGO_TARGET_DIR/release/pick
export TRIAL_PICK_RUNE=$CARGO_TARGET_DIR/release/selection
export TRIAL_PICK_QT=$CARGO_TARGET_DIR/pick-qt
mkdir -p "$CARGO_TARGET_DIR"
g++ -std=c++20 -fPIC -O2 -o "$TRIAL_PICK_QT" lab/desktop/next/selection/pick.cpp $(pkg-config --cflags --libs Qt6Quick)
cargo build --locked --release --manifest-path lab/desktop/gpui/Cargo.toml --bin pick
cargo build --locked --release --manifest-path lab/desktop/rune/Cargo.toml --bin selection
