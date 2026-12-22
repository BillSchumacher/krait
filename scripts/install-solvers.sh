#!/usr/bin/env bash
# Install the Tier 1 SMT solvers used by proved contract checks.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
set -euo pipefail

if [[ "$(uname -s)" == "Darwin" ]]; then
  brew install z3
  if command -v cvc5 >/dev/null 2>&1; then
    exit 0
  fi
  tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/cvc5.zip" \
    "https://github.com/cvc5/cvc5/releases/download/cvc5-1.5.0/cvc5-macOS-arm64-static.zip"
  unzip -q "$tmp/cvc5.zip" -d "$tmp"
  dest="/opt/homebrew/bin"
  if [[ ! -d "$dest" || ! -w "$dest" ]]; then
    dest="$HOME/.local/bin"
    mkdir -p "$dest"
    if [[ -n "${GITHUB_PATH:-}" ]]; then
      echo "$dest" >> "$GITHUB_PATH"
    fi
  fi
  cp "$tmp/cvc5-macOS-arm64-static/bin/cvc5" "$dest/cvc5"
  chmod +x "$dest/cvc5"
  exit 0
fi

sudo apt-get update
sudo apt-get install -y z3 cvc5
