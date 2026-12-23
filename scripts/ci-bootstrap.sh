#!/usr/bin/env bash
# Download the previous static self-hosted krait and use it as the only
# compiler for bootstrap verification, testing, and release packaging.
# Supports linux-amd64, linux-arm64, and darwin-arm64 without cargo or crates/.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

TAG="${KRAIT_BOOTSTRAP_TAG:-v0.1.11}"
VERSION="${TAG#v}"
TARGET="${KRAIT_TARGET:-linux-amd64}"
ASSET="krait-selfhost-${VERSION}-${TARGET}.tar.gz"
BASE="https://github.com/BillSchumacher/krait/releases/download/${TAG}"
WORKDIR="${KRAIT_BOOTSTRAP_DL:-/tmp/krait-bootstrap-dl}"

rm -rf "$WORKDIR"
mkdir -p "$WORKDIR"
cd "$WORKDIR"

echo "downloading ${ASSET} from ${TAG}"
curl -fsSL -o SHA256SUMS "${BASE}/SHA256SUMS"
curl -fsSL -o "$ASSET" "${BASE}/${ASSET}"
if command -v sha256sum >/dev/null 2>&1; then
  grep -F " ${ASSET}" SHA256SUMS | sha256sum -c -
else
  grep -F " ${ASSET}" SHA256SUMS | shasum -a 256 -c -
fi

tar -xzf "$ASSET"
test -f krait-selfhost
chmod +x krait-selfhost
BIN="$WORKDIR/krait-selfhost"

cd "$ROOT"

if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "darwin bootstrap with ${BIN} (${TARGET})"
  # The release compiler still prints unused-value warnings for generated if-statements.
  # shellcheck source=scripts/quiet-build.sh
  source "$ROOT/scripts/quiet-build.sh"
  quiet_build "$BIN" build selfhost/krait.kr --unproved --dynamic --target "$TARGET" --emit-c "$WORKDIR/stage1.c" -o "$WORKDIR/stage1"
  "$WORKDIR/stage1" build selfhost/krait.kr --unproved --dynamic --target "$TARGET" --emit-c "$WORKDIR/stage2.c" -o "$WORKDIR/stage2"
  "$WORKDIR/stage2" build selfhost/krait.kr --unproved --dynamic --target "$TARGET" --emit-c "$WORKDIR/stage3.c" -o "$WORKDIR/stage3"
  if cmp -s "$WORKDIR/stage2.c" "$WORKDIR/stage3.c"; then
    echo "fixed-point: stage2 and stage3 emitted C are equivalent"
  else
    echo "fixed-point check failed: stage2.c and stage3.c differ" >&2
    diff -u "$WORKDIR/stage2.c" "$WORKDIR/stage3.c" | head -80 >&2 || true
    exit 1
  fi
  echo "test selfhost suite with stage3"
  KRAIT_BIN="$WORKDIR/stage3" KRAIT_TEST_LINK=--dynamic KRAIT_TARGET="$TARGET" "$ROOT/scripts/test-selfhost.sh"
  echo "measure edit-to-binary latency with stage3"
  KRAIT_BIN="$WORKDIR/stage3" KRAIT_TEST_LINK=--dynamic KRAIT_TARGET="$TARGET" python3 "$ROOT/scripts/bench-edit-latency.py"
  if [[ "${KRAIT_SKIP_RELEASE:-}" == "1" ]]; then
    echo "skip release packaging"
    exit 0
  fi
  echo "release with stage3"
  KRAIT_BIN="$WORKDIR/stage3" \
    KRAIT_SELFHOST_RELEASE=1 \
    KRAIT_TARGET="$TARGET" \
    KRAIT_DIST="${KRAIT_DIST:-$WORKDIR/dist}" \
    "$ROOT/scripts/release.sh"
  exit 0
fi

echo "bootstrap with ${BIN}"
KRAIT_BIN="$BIN" "$ROOT/scripts/verify-selfhost-bootstrap.sh"

STAGE3="${KRAIT_BOOTSTRAP_DIR:-/tmp/krait-selfhost-bootstrap}/stage3"
echo "test selfhost suite with ${STAGE3}"
KRAIT_BIN="$STAGE3" "$ROOT/scripts/test-selfhost.sh"

echo "measure edit-to-binary latency with ${STAGE3}"
KRAIT_BIN="$STAGE3" python3 "$ROOT/scripts/bench-edit-latency.py"

if [[ "${KRAIT_SKIP_RELEASE:-}" == "1" ]]; then
  echo "skip release packaging"
  exit 0
fi

echo "release with ${STAGE3}"
KRAIT_BIN="$STAGE3" \
  KRAIT_SELFHOST_RELEASE=1 \
  KRAIT_TARGET="$TARGET" \
  KRAIT_DIST="${KRAIT_DIST:-$WORKDIR/dist}" \
  "$ROOT/scripts/release.sh"
