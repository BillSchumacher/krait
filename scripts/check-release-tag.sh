#!/usr/bin/env bash
# Confirm a release tag is SemVer vMAJOR.MINOR.PATCH with optional -rc.N.
# The compiler version is the tag. The tree does not store a VERSION file.
# License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
set -euo pipefail

TAG="${KRAIT_RELEASE_TAG:-}"

# workflow_dispatch on a branch sets GITHUB_REF_NAME to the branch.
# Only a tag ref is a release tag.
if [[ -z "${TAG}" && "${GITHUB_REF_TYPE:-}" == "tag" ]]; then
  TAG="${GITHUB_REF_NAME:-}"
fi

if [[ -z "${TAG}" ]]; then
  echo "no release tag; skipping version check"
  exit 0
fi

# SemVer: vMAJOR.MINOR.PATCH with optional -rc.N.
# Components reject leading zeros and segments of 10+ digits (i32 overflow).
num='(0|[1-9][0-9]{0,8})'
rc='-rc\.[1-9][0-9]{0,8}'
if [[ ! "${TAG}" =~ ^v${num}\.${num}\.${num}(${rc})?$ ]]; then
  echo "release tag must look like vMAJOR.MINOR.PATCH or vMAJOR.MINOR.PATCH-rc.N, got ${TAG}" >&2
  exit 1
fi

echo "release tag ${TAG}"
