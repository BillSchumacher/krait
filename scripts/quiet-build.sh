#!/usr/bin/env bash
# Run a compiler command and hide the known unused-value diagnostics.
# Other stderr, including real clang errors, is preserved.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).

quiet_build() {
  local err status
  err="$(mktemp)"
  set +e
  "$@" 2>"$err"
  status=$?
  set -e
  "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/drop-unused-value.sh" <"$err" >&2
  rm -f "$err"
  return "$status"
}
