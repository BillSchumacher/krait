#!/usr/bin/env bash
# Three-stage self-host bootstrap: stage0 -> stage1 -> stage2 -> stage3.
# Verifies stage2/stage3 emitted C are a deterministic fixed point.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

WORKDIR="${KRAIT_BOOTSTRAP_DIR:-/tmp/krait-selfhost-bootstrap}"
rm -rf "$WORKDIR"
mkdir -p "$WORKDIR"

if [[ -n "${KRAIT_BIN:-}" && -x "${KRAIT_BIN}" ]]; then
  STAGE0="$KRAIT_BIN"
else
  cargo build -p krait-cli -p krait-runtime
  STAGE0="$ROOT/target/debug/krait"
fi

RUNTIME=""
for candidate in \
  "${KRAIT_RUNTIME_LIB:-}" \
  "$ROOT/target/debug/libkrait_runtime.a" \
  "$ROOT/target/release/libkrait_runtime.a"
do
  if [[ -n "$candidate" && -f "$candidate" ]]; then
    RUNTIME="$candidate"
    break
  fi
done
if [[ -z "$RUNTIME" ]]; then
  echo "libkrait_runtime.a not found" >&2
  exit 1
fi

compile_c() {
  local c_path="$1"
  local bin_path="$2"
  clang -static "$c_path" "$RUNTIME" -lpthread -ldl -lm -o "$bin_path"
}

echo "stage0: host krait compiles selfhost/krait.kr"
"$STAGE0" build selfhost/krait.kr --unproved --static -o "$WORKDIR/stage0-kraitc"

echo "stage1: stage0 compiler compiles selfhost/krait.kr"
"$WORKDIR/stage0-kraitc" selfhost/krait.kr "$WORKDIR/stage1.c"
compile_c "$WORKDIR/stage1.c" "$WORKDIR/stage1"

echo "stage2: stage1 compiler compiles selfhost/krait.kr"
"$WORKDIR/stage1" selfhost/krait.kr "$WORKDIR/stage2.c"
compile_c "$WORKDIR/stage2.c" "$WORKDIR/stage2"

echo "stage3: stage2 compiler compiles selfhost/krait.kr"
"$WORKDIR/stage2" selfhost/krait.kr "$WORKDIR/stage3.c"
compile_c "$WORKDIR/stage3.c" "$WORKDIR/stage3"

if cmp -s "$WORKDIR/stage2.c" "$WORKDIR/stage3.c"; then
  echo "fixed-point: stage2 and stage3 emitted C are equivalent"
else
  echo "fixed-point check failed: stage2.c and stage3.c differ" >&2
  diff -u "$WORKDIR/stage2.c" "$WORKDIR/stage3.c" | head -80 >&2 || true
  exit 1
fi

echo "stage3 compiles examples/add.kr"
"$WORKDIR/stage3" examples/add.kr "$WORKDIR/add.c"
compile_c "$WORKDIR/add.c" "$WORKDIR/add"
"$WORKDIR/add"
echo "stage3 add.kr ok"

echo "stage3 rejects examples/type_error.kr"
if "$WORKDIR/stage3" examples/type_error.kr "$WORKDIR/bad.c"; then
  echo "type_error.kr should have been rejected" >&2
  exit 1
fi
echo "stage3 type_error.kr rejected"

echo "bootstrap verification passed"
