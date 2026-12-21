#!/usr/bin/env bash
# Resolve a Krait compiler, then self-compile. The self-hosted stages link
# the Krait runtime, so this script does not look up libkrait_runtime.a.
# Cargo is only used when the compiler is not already available.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -n "${KRAIT_BIN:-}" && -x "${KRAIT_BIN}" ]]; then
  STAGE0="$KRAIT_BIN"
else
  cargo build -p krait-cli
  STAGE0="$ROOT/target/debug/krait"
fi

export KRAIT_BIN="$STAGE0"
unset KRAIT_RUNTIME_LIB
exec "$ROOT/scripts/selfcompile.sh"
