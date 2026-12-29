#!/bin/sh
# Run from the Cargo workspace when the project provides no build command.
set -eu
case "$#:$*" in
    0:|1:--compile-tests) ;;
    *) echo 'usage: cross-build.sh [--compile-tests]' >&2; exit 2 ;;
esac
target=x86_64-pc-windows-msvc
cargo test --workspace --all-targets
cargo xwin build --workspace --release --target "$target"
if [ "$#" -eq 1 ]; then
    cargo xwin test --workspace --no-run --target "$target"
fi
