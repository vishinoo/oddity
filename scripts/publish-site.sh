#!/usr/bin/env bash
# Export a static snapshot of the dashboard and push it to the gh-pages branch (GitHub Pages).
# Usage: scripts/publish-site.sh [--no-export]   (run `python -m oddity refresh` first for fresh odds)
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
[ "${1:-}" = "--no-export" ] || "$PY" -m oddity export-site --out site

WT=$(mktemp -d)
trap 'git worktree remove --force "$WT" 2>/dev/null || true' EXIT
if git ls-remote --exit-code --heads origin gh-pages >/dev/null 2>&1; then
  git fetch -q origin gh-pages
  git worktree add -q -B gh-pages "$WT" origin/gh-pages
else
  git worktree add -q --detach "$WT"
  git -C "$WT" checkout -q --orphan gh-pages
fi
git -C "$WT" rm -rqf --ignore-unmatch . >/dev/null
cp -R site/. "$WT"/
git -C "$WT" add -A
git -C "$WT" commit -qm "Demo snapshot $(date -u +%Y-%m-%dT%H:%MZ)" || echo "No changes to publish."
git -C "$WT" push -q origin gh-pages
echo "Published. GitHub Pages serves it from the gh-pages branch in a minute or two."
