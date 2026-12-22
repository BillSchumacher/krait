#!/usr/bin/env bash
# Download the previous static self-hosted krait and use it as the only
# compiler for bootstrap verification and release packaging.
# This script does not invoke cargo or crates/.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

TAG="${KRAIT_BOOTSTRAP_TAG:-v0.1.4}"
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
grep -F " ${ASSET}" SHA256SUMS | sha256sum -c -

tar -xzf "$ASSET"
test -f krait-selfhost
chmod +x krait-selfhost
BIN="$WORKDIR/krait-selfhost"

cd "$ROOT"
echo "bootstrap with ${BIN}"
KRAIT_BIN="$BIN" "$ROOT/scripts/verify-selfhost-bootstrap.sh"

STAGE3="${KRAIT_BOOTSTRAP_DIR:-/tmp/krait-selfhost-bootstrap}/stage3"
echo "test selfhost suite with ${STAGE3}"
KRAIT_BIN="$STAGE3" "$ROOT/scripts/test-selfhost.sh"

echo "release with ${STAGE3}"
KRAIT_BIN="$STAGE3" \
  KRAIT_SELFHOST_RELEASE=1 \
  KRAIT_TARGET="$TARGET" \
  KRAIT_DIST="${KRAIT_DIST:-$WORKDIR/dist}" \
  "$ROOT/scripts/release.sh"
