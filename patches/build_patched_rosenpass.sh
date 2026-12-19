#!/bin/bash
# Build the patched Rosenpass v0.2.3 binary used by experiment E9 (M5-2).
#
# The patch (rosenpass-v0.2.3-write-log.patch) adds a write-outcome record to
# rosenpass/src/app_server.rs: after the `wg set` child exits, the detached
# thread appends one JSON line {t, peer, reason, dev, exit_code} to the file
# named by ROSENPASS_WRITE_LOG.  With the variable unset, behaviour is that of
# the released v0.2.3 binary.
#
# Prerequisites (Ubuntu 24.04): build-essential cmake pkg-config libssl-dev
# libsodium-dev, a Rust toolchain (cargo/rustc), and the upstream source at tag
# v0.2.3 (commit 512fe426be9281366d92a910d391fe8ddd72bd10).  On the lab VM the
# toolchain was installed via rsproxy.cn (RUSTUP_DIST_SERVER=https://rsproxy.cn,
# cargo source replacement sparse+https://rsproxy.cn/index/); bindgen needed
# BINDGEN_EXTRA_CLANG_ARGS pointing at gcc's include directory.
#
# Usage:
#   bash patches/build_patched_rosenpass.sh /path/to/rosenpass-checkout
set -euo pipefail

SRC="${1:?usage: build_patched_rosenpass.sh <rosenpass v0.2.3 checkout>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
PATCH="$HERE/rosenpass-v0.2.3-write-log.patch"

cd "$SRC"
if ! grep -q ROSENPASS_WRITE_LOG rosenpass/src/app_server.rs; then
  patch -p1 < "$PATCH"
fi

if [ -z "${BINDGEN_EXTRA_CLANG_ARGS:-}" ] && command -v gcc >/dev/null; then
  export BINDGEN_EXTRA_CLANG_ARGS="-I$(gcc -print-file-name=include)"
fi

cargo build --release -p rosenpass
ls -l target/release/rosenpass
echo "Install with: sudo install -m755 target/release/rosenpass /usr/local/bin/rosenpass-patched"
