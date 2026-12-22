#!/usr/bin/env bash
# Build versioned, self-contained Krait release archives using a self-hosted krait binary.
# Does not invoke cargo or crates/.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DIST="${KRAIT_DIST:-$ROOT/dist}"
TARGET="${KRAIT_TARGET:-linux-amd64}"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"

require_static() {
  local bin="$1"
  local report
  report="$(ldd "$bin" 2>&1 || true)"
  if [[ "$report" == *"not a dynamic executable"* || "$report" == *"statically linked"* ]]; then
    return 0
  fi
  echo "release binary is not static: $bin" >&2
  echo "$report" >&2
  exit 1
}

if [[ -z "${KRAIT_BIN:-}" || ! -x "${KRAIT_BIN}" ]]; then
  echo "KRAIT_BIN must point to an executable self-hosted krait compiler" >&2
  exit 1
fi

mkdir -p "$DIST"

echo "selfhost release ${VERSION} for ${TARGET}"
"$KRAIT_BIN" release --out "$DIST" --target "$TARGET" --selfhost

if [[ "${KRAIT_REQUIRE_STATIC:-}" == "1" ]]; then
  if [[ -f "$DIST/krait-selfhost" ]]; then
    require_static "$DIST/krait-selfhost"
  fi
fi

echo "verifying SHA256SUMS"
if command -v sha256sum >/dev/null 2>&1; then
  (cd "$DIST" && sha256sum -c SHA256SUMS)
else
  (cd "$DIST" && shasum -a 256 -c SHA256SUMS)
fi

echo "release artifacts in $DIST"
ls -l "$DIST"
