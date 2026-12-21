#!/usr/bin/env bash
# Build versioned, self-contained Krait release archives.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DIST="${KRAIT_DIST:-$ROOT/dist}"
TARGET="${KRAIT_TARGET:-linux-amd64}"
VERSION="$(awk -F'"' '/^version = / { print $2; exit }' Cargo.toml)"

mkdir -p "$DIST"

if [[ -n "${KRAIT_BIN:-}" && -x "${KRAIT_BIN}" ]]; then
  HOST_BIN="$KRAIT_BIN"
else
  echo "building host krait ${VERSION} for ${TARGET}"
  if rustup target list --installed | grep -q 'x86_64-unknown-linux-musl' && [[ "$TARGET" == "linux-amd64" || "$TARGET" == "linux-x86_64" ]]; then
    cargo build --release -p krait-cli -p krait-runtime --target x86_64-unknown-linux-musl
    HOST_BIN="$ROOT/target/x86_64-unknown-linux-musl/release/krait"
  else
    cargo build --release -p krait-cli -p krait-runtime
    HOST_BIN="$ROOT/target/release/krait"
  fi
fi

if [[ ! -f "$ROOT/target/debug/libkrait_runtime.a" && ! -f "$ROOT/target/release/libkrait_runtime.a" ]]; then
  cargo build -p krait-runtime
fi

export KRAIT_RELEASE_BIN="$HOST_BIN"
export KRAIT_RUNTIME_LIB="${KRAIT_RUNTIME_LIB:-}"
if [[ -z "$KRAIT_RUNTIME_LIB" ]]; then
  if [[ -f "$ROOT/target/release/libkrait_runtime.a" ]]; then
    export KRAIT_RUNTIME_LIB="$ROOT/target/release/libkrait_runtime.a"
  elif [[ -f "$ROOT/target/debug/libkrait_runtime.a" ]]; then
    export KRAIT_RUNTIME_LIB="$ROOT/target/debug/libkrait_runtime.a"
  fi
fi

"$HOST_BIN" release --out "$DIST" --target "$TARGET" --selfhost

echo "verifying SHA256SUMS"
(cd "$DIST" && sha256sum -c SHA256SUMS)

echo "release artifacts in $DIST"
ls -l "$DIST"
