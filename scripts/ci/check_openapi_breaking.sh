#!/usr/bin/env bash
# Compare packages/regulog-server/openapi.json with the one at a git ref.
#
#   scripts/ci/check_openapi_breaking.sh [base-ref]     # default: origin/main
#
# Exits 1 on a breaking change, or 0 when ALLOW_BREAKING=true. Needs oasdiff on PATH;
# .github/workflows/api-compat.yml has the version CI uses.
set -euo pipefail

base_ref="${1:-origin/main}"
root="$(git rev-parse --show-toplevel)"
spec=packages/regulog-server/openapi.json

git rev-parse --verify --quiet "$base_ref^{commit}" > /dev/null \
  || { echo "unknown git ref: $base_ref" >&2; exit 2; }
if ! git cat-file -e "$base_ref:$spec" 2> /dev/null; then
  echo "$base_ref has no $spec, so there is nothing to compare with."
  exit 0
fi

base="$(mktemp)"
trap 'rm -f "$base"' EXIT
git show "$base_ref:$spec" > "$base"

rc=0
oasdiff breaking "$base" "$root/$spec" \
  --severity-levels "$root/scripts/ci/oasdiff-severity.txt" --fail-on WARN || rc=$?
if [ "$rc" -eq 0 ]; then
  echo "No breaking changes to the /v1 API."
elif [ "$rc" -eq 1 ] && [ "${ALLOW_BREAKING:-false}" = "true" ]; then
  echo "Breaking changes allowed: the pull request has the breaking-change label."
else
  echo "See documentation/docs/reference/api-versioning.md." >&2
  exit "$rc"
fi
