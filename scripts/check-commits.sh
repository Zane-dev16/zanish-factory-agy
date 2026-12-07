#!/usr/bin/env bash
# Pre-merge commit-protocol check: verify hook wiring and range-check base..HEAD.
set -u
REPO="${1:-.}"
PKG="$(cd "$(dirname "$0")/.." && pwd)"

if ! git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1; then
  echo "FAIL: $REPO is not a git repo (cannot check hooks or commit range)"
  exit 1
fi

python3 "$PKG/scripts/commit-guard.py" --hooks "$REPO" || exit $?

if ! git -C "$REPO" rev-parse --verify --quiet "HEAD^{commit}" >/dev/null 2>&1; then
  echo "SKIP: no HEAD commit to measure (unborn branch; range check not run — NOT A PASS)"
  exit 0
fi

BASE=""
if ref="$(git -C "$REPO" symbolic-ref refs/remotes/origin/HEAD 2>/dev/null)" \
  && [ -n "$ref" ] \
  && git -C "$REPO" rev-parse --verify --quiet "${ref}^{commit}" >/dev/null 2>&1; then
  BASE="$ref"
else
  for ref in origin/main origin/master main master; do
    if git -C "$REPO" rev-parse --verify --quiet "${ref}^{commit}" >/dev/null 2>&1; then
      BASE="$ref"
      break
    fi
  done
fi

if [ -z "$BASE" ]; then
  echo "SKIP: no base branch (origin/HEAD, origin/main, origin/master, main, master) to measure (range check not run — NOT A PASS)"
  exit 0
fi

RANGE_OUT="$(python3 "$PKG/scripts/commit-guard.py" --range "$BASE..HEAD" "$REPO" 2>&1)"
RANGE_RC=$?
printf '%s\n' "$RANGE_OUT"
if [ "$RANGE_RC" -ne 0 ]; then
  exit "$RANGE_RC"
fi
if printf '%s\n' "$RANGE_OUT" | grep -qF "range clean: no commits in range"; then
  echo "SKIP: range $BASE..HEAD has 0 commits to check (nothing to measure — NOT A PASS)"
else
  echo "PASS: check-commits verified hooks and range $BASE..HEAD"
fi
exit 0
