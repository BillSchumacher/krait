#!/usr/bin/env bash
# Drop clang -Wunused-value diagnostics from a bootstrap compiler.
# Generated if-statements leave an unused statement-expression value.
# The v0.1.10 release compiler does not pass -Wno-unused-value.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

awk '
  /warning: expression result unused \[-Wunused-value\]/ { skip = 2; dropped = 1; next }
  skip > 0 { skip--; next }
  /^[0-9]+ warnings? generated\.$/ {
    if (dropped == 1) { dropped = 0; next }
  }
  { print }
'
