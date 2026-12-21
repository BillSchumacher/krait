#!/usr/bin/env bash
# Resolve a Krait compiler and libkrait_runtime.a, then self-compile.
# Cargo is only used when those tools are not already available.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -n "${KRAIT_BIN:-}" && -x "${KRAIT_BIN}" ]]; then
  STAGE0="$KRAIT_BIN"
else
  cargo build -p krait-cli -p krait-runtime
  STAGE0="$ROOT/target/debug/krait"
fi

find_runtime() {
  local candidate
  local beside=""
  if [[ -n "${KRAIT_BIN:-}" ]]; then
    beside="$(dirname "$KRAIT_BIN")/libkrait_runtime.a"
  fi
  for candidate in \
    "${KRAIT_RUNTIME_LIB:-}" \
    "$beside" \
    "$ROOT/target/debug/libkrait_runtime.a" \
    "$ROOT/target/release/libkrait_runtime.a"
  do
    if [[ -n "$candidate" && -f "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  local dir
  for dir in "$ROOT/target/debug/deps" "$ROOT/target/release/deps"; do
    if [[ -d "$dir" ]]; then
      candidate="$(find "$dir" -maxdepth 1 -name 'libkrait_runtime-*.a' | head -n 1 || true)"
      if [[ -n "$candidate" && -f "$candidate" ]]; then
        printf '%s\n' "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

RUNTIME="$(find_runtime || true)"
if [[ -z "$RUNTIME" ]]; then
  cargo build -p krait-runtime
  RUNTIME="$(find_runtime || true)"
fi
if [[ -z "$RUNTIME" ]]; then
  echo "libkrait_runtime.a not found" >&2
  exit 1
fi

export KRAIT_BIN="$STAGE0"
export KRAIT_RUNTIME_LIB="$RUNTIME"
exec "$ROOT/scripts/selfcompile.sh"
