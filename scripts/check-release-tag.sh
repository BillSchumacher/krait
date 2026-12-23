#!/usr/bin/env bash
# Confirm a release tag is legacy v0.x.y or CalVer vYY.M.N[rcX].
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

# Legacy SemVer for the v0 line: v0.MINOR.PATCH (no prerelease suffix).
legacy_ok=0
if [[ "${TAG}" =~ ^v0\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
  legacy_ok=1
fi

# CalVer: vYY.M.N or vYY.M.NrcX
# YY is exactly two digits; M is 1-12 with no leading zero; N is 0-based;
# optional rcX uses a positive integer X with no leading zero.
calver_ok=0
if [[ "${TAG}" =~ ^v[0-9]{2}\.(1[0-2]|[1-9])\.(0|[1-9][0-9]*)(rc[1-9][0-9]*)?$ ]]; then
  calver_ok=1
fi

if [[ "${legacy_ok}" -ne 1 && "${calver_ok}" -ne 1 ]]; then
  echo "release tag must look like v0.x.y or vYY.M.N[rcX], got ${TAG}" >&2
  exit 1
fi

echo "release tag ${TAG}"
