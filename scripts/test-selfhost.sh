#!/usr/bin/env bash
# Run the standalone self-hosted compiler test suite without Cargo or crates/.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec python3 "$ROOT/tests/selfhost/run.py" "$@"
