#!/usr/bin/env bash
# Point core.hooksPath at the plugin's tracked hooks dir (absolute).
set -u
PKG="$(cd "$(dirname "$0")/.." && pwd)"
HOOKS="$PKG/scripts/hooks"
targets=("${@:-$PKG}")
for repo in "${targets[@]}"; do
  if ! git -C "$repo" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "skip: not a git repo: $repo"
    continue
  fi
  git -C "$repo" config core.hooksPath "$HOOKS"
  echo "installed: $repo -> core.hooksPath=$HOOKS"
done
