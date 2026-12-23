#!/usr/bin/env bash
# Compile the Krait compiler with a Krait binary. Each stage links
# selfhost/runtime.kr and the Linux assembly runtime, not an archive.
# This script does not invoke cargo or the linker.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -z "${KRAIT_BIN:-}" || ! -x "${KRAIT_BIN}" ]]; then
  echo "KRAIT_BIN must be the krait compiler to self-compile with" >&2
  exit 1
fi

WORKDIR="${KRAIT_BOOTSTRAP_DIR:-/tmp/krait-selfhost-bootstrap}"
rm -rf "$WORKDIR"
mkdir -p "$WORKDIR"

# The release compiler still prints unused-value warnings for generated if-statements.
# shellcheck source=scripts/quiet-build.sh
source "$ROOT/scripts/quiet-build.sh"

TARGET_ARGS=()
if [[ -n "${KRAIT_TARGET:-}" ]]; then
  TARGET_ARGS=(--target "$KRAIT_TARGET")
fi

echo "stage0: krait compiles selfhost/krait.kr"
quiet_build "$KRAIT_BIN" build selfhost/krait.kr --unproved --static "${TARGET_ARGS[@]}" -o "$WORKDIR/stage0-kraitc"

echo "stage1: stage0 compiler compiles and links selfhost/krait.kr"
"$WORKDIR/stage0-kraitc" build selfhost/krait.kr --unproved --static "${TARGET_ARGS[@]}" --emit-c "$WORKDIR/stage1.c" -o "$WORKDIR/stage1"

echo "stage2: stage1 compiler compiles and links selfhost/krait.kr"
"$WORKDIR/stage1" build selfhost/krait.kr --unproved --static "${TARGET_ARGS[@]}" --emit-c "$WORKDIR/stage2.c" -o "$WORKDIR/stage2"

echo "stage3: stage2 compiler compiles and links selfhost/krait.kr"
"$WORKDIR/stage2" build selfhost/krait.kr --unproved --static "${TARGET_ARGS[@]}" --emit-c "$WORKDIR/stage3.c" -o "$WORKDIR/stage3"

if cmp -s "$WORKDIR/stage2.c" "$WORKDIR/stage3.c"; then
  echo "fixed-point: stage2 and stage3 emitted C are equivalent"
else
  echo "fixed-point check failed: stage2.c and stage3.c differ" >&2
  diff -u "$WORKDIR/stage2.c" "$WORKDIR/stage3.c" | head -80 >&2 || true
  exit 1
fi

echo "stage3 compiles examples/add.kr"
"$WORKDIR/stage3" build examples/add.kr --static "${TARGET_ARGS[@]}" --emit-c "$WORKDIR/add.c" -o "$WORKDIR/add"
"$WORKDIR/add"
echo "stage3 add.kr ok"

echo "stage3 rejects examples/type_error.kr"
if "$WORKDIR/stage3" check examples/type_error.kr; then
  echo "type_error.kr should have been rejected" >&2
  exit 1
fi
echo "stage3 type_error.kr rejected"

echo "bootstrap verification passed"
