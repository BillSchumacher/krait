#!/usr/bin/env bash
# Compile the Krait compiler with a Krait binary and link the emitted C
# against libkrait_runtime.a. This script does not invoke cargo.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -z "${KRAIT_BIN:-}" || ! -x "${KRAIT_BIN}" ]]; then
  echo "KRAIT_BIN must be the krait compiler to self-compile with" >&2
  exit 1
fi
if [[ -z "${KRAIT_RUNTIME_LIB:-}" || ! -f "${KRAIT_RUNTIME_LIB}" ]]; then
  echo "KRAIT_RUNTIME_LIB must be libkrait_runtime.a" >&2
  exit 1
fi

WORKDIR="${KRAIT_BOOTSTRAP_DIR:-/tmp/krait-selfhost-bootstrap}"
rm -rf "$WORKDIR"
mkdir -p "$WORKDIR"

compile_c() {
  local c_path="$1"
  local bin_path="$2"
  clang -static "$c_path" "$KRAIT_RUNTIME_LIB" -lpthread -ldl -lm -o "$bin_path"
}

echo "stage0: krait compiles selfhost/krait.kr"
"$KRAIT_BIN" build selfhost/krait.kr --unproved --static -o "$WORKDIR/stage0-kraitc"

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
