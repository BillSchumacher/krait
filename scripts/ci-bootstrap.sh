#!/usr/bin/env bash
# Download the previous static self-hosted krait and use it as the only
# compiler for bootstrap verification, testing, and release packaging.
# Supports linux-amd64, linux-arm64, and darwin-arm64 without cargo or crates/.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

TAG="${KRAIT_BOOTSTRAP_TAG:-v0.1.12}"
VERSION="${TAG#v}"

# Prefer an explicit KRAIT_TARGET (CI matrix sets it). When unset, detect the
# host instead of silently defaulting to linux-amd64 on aarch64/arm64.
detect_host_target() {
  local os arch
  os="$(uname -s)"
  arch="$(uname -m)"
  case "${os}/${arch}" in
    Linux/x86_64) echo "linux-amd64" ;;
    Linux/aarch64|Linux/arm64) echo "linux-arm64" ;;
    Darwin/arm64|Darwin/aarch64) echo "darwin-arm64" ;;
    *) echo "" ;;
  esac
}

if [[ -n "${KRAIT_TARGET:-}" ]]; then
  TARGET="${KRAIT_TARGET}"
else
  TARGET="$(detect_host_target)"
  if [[ -z "${TARGET}" ]]; then
    echo "KRAIT_TARGET is unset and host $(uname -s)/$(uname -m) is not a known release target" >&2
    exit 1
  fi
fi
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

baseline_env_true() {
  case "${1:-}" in
    1|true|TRUE|yes|YES) return 0 ;;
    *) return 1 ;;
  esac
}

record_baseline_if_requested() {
  # Opt-in only: regular PR CI sets KRAIT_SKIP_RELEASE=1 and leaves this unset,
  # so we do not add a second full compile on the fast path.
  if [[ "${KRAIT_RECORD_BASELINE:-}" != "1" ]]; then
    return 0
  fi
  local stage3="$1"
  local out="${KRAIT_BASELINE_OUT:-}"
  if [[ -z "${out}" ]]; then
    echo "KRAIT_RECORD_BASELINE=1 requires KRAIT_BASELINE_OUT" >&2
    exit 1
  fi
  if [[ ! -x "${stage3}" ]]; then
    echo "baseline capture needs executable stage3 at ${stage3}" >&2
    exit 1
  fi
  mkdir -p "$(dirname "${out}")"
  # Drop a stale artifact so a failed capture cannot leave a previous row.
  : > "${out}"
  local commit_sha
  commit_sha="$(git -C "${ROOT}" rev-parse HEAD)"
  local release_tag="${KRAIT_BASELINE_TAG:-}"
  if [[ -z "${release_tag}" ]]; then
    echo "KRAIT_RECORD_BASELINE=1 requires KRAIT_BASELINE_TAG (SemVer, e.g. v0.1.12)" >&2
    exit 1
  fi
  # Fail closed on branch names like "main" from workflow_dispatch ref_name.
  python3 "${ROOT}/scripts/bench_compare.py" --check-tag "${release_tag}"
  echo "record baseline with ${stage3} -> ${out} (tag ${release_tag})"
  # Cold/warm rows use isolated TemporaryDirectory caches inside bench-baseline.py
  # (never the checkout .krait-cache restored by actions/cache).
  local -a capture_args=(
    --krait-bin "${stage3}"
    --source-root "${ROOT}"
    --release-tag "${release_tag}"
    --commit-sha "${commit_sha}"
    --bootstrap-tag "${TAG}"
    --out "${out}"
    --cache-state "${KRAIT_BASELINE_CACHE_STATE:-both}"
  )
  if baseline_env_true "${KRAIT_BASELINE_QUICK:-}"; then
    capture_args+=(--quick)
  fi
  if baseline_env_true "${KRAIT_BASELINE_SKIP_RUNTIME:-}"; then
    capture_args+=(--skip-runtime)
  fi
  if baseline_env_true "${KRAIT_BASELINE_SKIP_PROVE:-}"; then
    capture_args+=(--skip-prove)
  fi
  KRAIT_BIN="${stage3}" python3 "${ROOT}/scripts/bench-baseline.py" "${capture_args[@]}"
  if [[ ! -s "${out}" ]]; then
    echo "baseline capture wrote no rows to ${out}" >&2
    exit 1
  fi
  if [[ -n "${KRAIT_COMPARE_BASELINE:-}" ]]; then
    echo "compare baseline against ${KRAIT_COMPARE_BASELINE} (report-only, target ${TARGET})"
    KRAIT_BIN="${stage3}" python3 "${ROOT}/scripts/bench-baseline.py" \
      --compare "${KRAIT_COMPARE_BASELINE}" \
      --baselines "${KRAIT_BASELINES:-${ROOT}/docs/perf/baselines.jsonl}" \
      --candidate "${out}" \
      --target "${TARGET}" \
      --markdown
  fi
}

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
  STAGE3="$WORKDIR/stage3"
  echo "test selfhost suite with stage3"
  KRAIT_BIN="$STAGE3" KRAIT_TEST_LINK=--dynamic KRAIT_TARGET="$TARGET" "$ROOT/scripts/test-selfhost.sh"
  echo "measure edit-to-binary latency with stage3"
  KRAIT_BIN="$STAGE3" KRAIT_TEST_LINK=--dynamic KRAIT_TARGET="$TARGET" python3 "$ROOT/scripts/bench-edit-latency.py"
  record_baseline_if_requested "$STAGE3"
  if [[ "${KRAIT_SKIP_RELEASE:-}" == "1" ]]; then
    echo "skip release packaging"
    exit 0
  fi
  echo "release with stage3"
  KRAIT_BIN="$STAGE3" \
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

record_baseline_if_requested "$STAGE3"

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
