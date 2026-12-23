#!/usr/bin/env bash
# Build versioned, self-contained Krait release archives using a self-hosted krait binary.
# Does not invoke cargo or crates/.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DIST="${KRAIT_DIST:-$ROOT/dist}"
TARGET="${KRAIT_TARGET:-linux-amd64}"
VERSION=""
if TAG="$(git -C "${ROOT}" describe --exact-match --tags HEAD 2>/dev/null)"; then
  legacy_ok=0
  calver_ok=0
  if [[ "${TAG}" =~ ^v0\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
    legacy_ok=1
  fi
  if [[ "${TAG}" =~ ^v[0-9]{2}\.(1[0-2]|[1-9])\.(0|[1-9][0-9]*)(rc[1-9][0-9]*)?$ ]]; then
    calver_ok=1
  fi
  if [[ "${legacy_ok}" -eq 1 || "${calver_ok}" -eq 1 ]]; then
    VERSION="${TAG#v}"
  fi
fi
if [[ -z "${VERSION}" ]]; then
  VERSION="$(git -C "${ROOT}" rev-parse --short=12 HEAD)"
fi

require_static() {
  local bin="$1"
  local report
  report="$(ldd "${bin}" 2>&1 || true)"
  if [[ "${report}" == *"not a dynamic executable"* || "${report}" == *"statically linked"* ]]; then
    return 0
  fi
  echo "release binary is not static: ${bin}" >&2
  echo "${report}" >&2
  exit 1
}

if [[ -z "${KRAIT_BIN:-}" || ! -x "${KRAIT_BIN}" ]]; then
  echo "KRAIT_BIN must point to an executable self-hosted krait compiler" >&2
  exit 1
fi

mkdir -p "${DIST}"

echo "selfhost release ${VERSION} for ${TARGET}"
"${KRAIT_BIN}" release --out "${DIST}" --target "${TARGET}" --selfhost

if [[ "${KRAIT_REQUIRE_STATIC:-}" == "1" ]]; then
  shopt -s nullglob
  archives=("${DIST}"/krait-*-"${TARGET}".tar.gz "${DIST}"/krait-selfhost-*-"${TARGET}".tar.gz)
  if [[ ${#archives[@]} -eq 0 ]]; then
    echo "release static check found no archives for ${TARGET}" >&2
    exit 1
  fi
  check_dir="$(mktemp -d)"
  for archive in "${archives[@]}"; do
    rm -rf "${check_dir}"
    mkdir -p "${check_dir}"
    tar -xzf "${archive}" -C "${check_dir}"
    bin=""
    if [[ -f "${check_dir}/krait-selfhost" ]]; then
      bin="${check_dir}/krait-selfhost"
    elif [[ -f "${check_dir}/krait" ]]; then
      bin="${check_dir}/krait"
    fi
    if [[ -z "${bin}" ]]; then
      echo "release archive has no compiler binary: ${archive}" >&2
      exit 1
    fi
    require_static "${bin}"
  done
  rm -rf "${check_dir}"
fi

echo "verifying SHA256SUMS"
if command -v sha256sum >/dev/null 2>&1; then
  (cd "${DIST}" && sha256sum -c SHA256SUMS)
else
  (cd "${DIST}" && shasum -a 256 -c SHA256SUMS)
fi

echo "release artifacts in ${DIST}"
ls -l "${DIST}"
