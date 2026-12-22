#!/usr/bin/env bash
# Resolve a Krait compiler, then self-compile. The self-hosted stages link
# the Krait runtime, so this script does not look up libkrait_runtime.a.
# Cargo is only used when the compiler is not already available.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -z "${KRAIT_BIN:-}" || ! -x "${KRAIT_BIN}" ]]; then
  echo "KRAIT_BIN must point to an executable krait bootstrap compiler" >&2
  exit 1
fi

export KRAIT_BIN
unset KRAIT_RUNTIME_LIB
exec "$ROOT/scripts/selfcompile.sh"
