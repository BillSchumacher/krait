#!/usr/bin/env bash
# Build versioned, self-contained Krait release archives.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DIST="${KRAIT_DIST:-$ROOT/dist}"
TARGET="${KRAIT_TARGET:-linux-amd64}"
VERSION="$(awk -F'"' '/^version = / { print $2; exit }' Cargo.toml)"

rust_target_for() {
  if [[ -n "${KRAIT_RUST_TARGET:-}" ]]; then
    printf '%s\n' "$KRAIT_RUST_TARGET"
    return
  fi
  case "$TARGET" in
    linux-amd64|linux-x86_64|x86_64-unknown-linux-musl)
      printf '%s\n' "x86_64-unknown-linux-musl"
      ;;
    linux-arm64|linux-aarch64|aarch64-unknown-linux-musl)
      printf '%s\n' "aarch64-unknown-linux-musl"
      ;;
    darwin-arm64|macos-arm64|aarch64-apple-darwin)
      printf '%s\n' "aarch64-apple-darwin"
      ;;
    *)
      printf '%s\n' ""
      ;;
  esac
}

find_runtime() {
  local candidate
  local -a candidates=()
  if [[ -n "${KRAIT_RUNTIME_LIB:-}" ]]; then
    candidates+=("${KRAIT_RUNTIME_LIB}")
  fi
  # A musl or cross runtime must not be linked into a host-target archive.
  if [[ "$USE_FOREIGN_RUNTIME" == "1" ]]; then
    candidates+=(
      "$ROOT/target/${RUST_TARGET}/release/libkrait_runtime.a"
      "$ROOT/target/${RUST_TARGET}/debug/libkrait_runtime.a"
    )
  fi
  candidates+=(
    "$ROOT/target/release/libkrait_runtime.a"
    "$ROOT/target/debug/libkrait_runtime.a"
  )
  for candidate in "${candidates[@]}"; do
    if [[ -n "$candidate" && -f "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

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

mkdir -p "$DIST"

# A self-hosted krait writes the archives and SHA256SUMS itself.
# This path does not invoke cargo or crates/.
if [[ -n "${KRAIT_BIN:-}" && -x "${KRAIT_BIN}" && "${KRAIT_SELFHOST_RELEASE:-}" == "1" ]]; then
  echo "selfhost release ${VERSION} for ${TARGET}"
  "$KRAIT_BIN" release --out "$DIST" --target "$TARGET" --selfhost
  echo "verifying SHA256SUMS"
  if command -v sha256sum >/dev/null 2>&1; then
    (cd "$DIST" && sha256sum -c SHA256SUMS)
  else
    (cd "$DIST" && shasum -a 256 -c SHA256SUMS)
  fi
  echo "release artifacts in $DIST"
  ls -l "$DIST"
  exit 0
fi

RUST_TARGET="$(rust_target_for)"
USE_FOREIGN_RUNTIME=0
if [[ -z "${KRAIT_BIN:-}" && -n "$RUST_TARGET" ]] && rustup target list --installed | grep -qx "$RUST_TARGET"; then
  USE_FOREIGN_RUNTIME=1
fi

if [[ -n "${KRAIT_BIN:-}" && -x "${KRAIT_BIN}" ]]; then
  HOST_BIN="$KRAIT_BIN"
else
  echo "building host krait ${VERSION} for ${TARGET}"
  if [[ -n "$RUST_TARGET" ]] && rustup target list --installed | grep -qx "$RUST_TARGET"; then
    cargo build --release -p krait-cli -p krait-runtime --target "$RUST_TARGET"
    HOST_BIN="$ROOT/target/${RUST_TARGET}/release/krait"
  elif [[ -n "$RUST_TARGET" && "${KRAIT_REQUIRE_STATIC:-}" == "1" ]]; then
    echo "Rust target ${RUST_TARGET} is required for a static ${TARGET} release" >&2
    exit 1
  else
    cargo build --release -p krait-cli -p krait-runtime
    HOST_BIN="$ROOT/target/release/krait"
  fi
fi

if [[ "$USE_FOREIGN_RUNTIME" == "1" ]]; then
  cargo build -p krait-runtime --target "$RUST_TARGET" --release
fi
if ! find_runtime >/dev/null; then
  cargo build -p krait-runtime
fi

export KRAIT_RELEASE_BIN="$HOST_BIN"
if [[ -z "${KRAIT_RUNTIME_LIB:-}" ]]; then
  KRAIT_RUNTIME_LIB="$(find_runtime || true)"
  export KRAIT_RUNTIME_LIB
fi
echo "runtime library: ${KRAIT_RUNTIME_LIB:-missing}"

PACKAGE_TARGET="$TARGET"
if [[ "$USE_FOREIGN_RUNTIME" == "1" ]]; then
  case "$RUST_TARGET" in
    x86_64-unknown-linux-musl) PACKAGE_TARGET="linux-amd64-musl" ;;
    aarch64-unknown-linux-musl) PACKAGE_TARGET="linux-arm64-musl" ;;
  esac
fi

"$HOST_BIN" release --out "$DIST" --target "$PACKAGE_TARGET" --selfhost

if [[ "${KRAIT_REQUIRE_STATIC:-}" == "1" ]]; then
  require_static "$HOST_BIN"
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
