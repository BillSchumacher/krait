#!/usr/bin/env bash
# Confirm a release tag matches the workspace version.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(awk -F'"' '/^version = / { print $2; exit }' "$ROOT/Cargo.toml")"
TAG="${KRAIT_RELEASE_TAG:-}"

# workflow_dispatch on a branch sets GITHUB_REF_NAME to the branch.
# Only a tag ref is a release tag.
if [[ -z "$TAG" && "${GITHUB_REF_TYPE:-}" == "tag" ]]; then
  TAG="${GITHUB_REF_NAME:-}"
fi

if [[ -z "$TAG" ]]; then
  echo "no release tag; skipping version check"
  exit 0
fi

if [[ ! "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "release tag must look like v${VERSION}, got ${TAG}" >&2
  exit 1
fi

if [[ "${TAG#v}" != "$VERSION" ]]; then
  echo "tag ${TAG} does not match Cargo.toml version ${VERSION}" >&2
  exit 1
fi

echo "release tag ${TAG} matches Cargo.toml ${VERSION}"
