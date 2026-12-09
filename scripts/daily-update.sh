#!/usr/bin/env bash
# Morning job: pull last night's results and today's odds, then republish the GitHub Pages demo.
# Installed as a launchd agent by scripts/install-daily.sh; logs go to data/daily-update.log.
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")/.."
echo "=== $(date) ==="
.venv/bin/python -m oddity refresh
scripts/publish-site.sh
echo "=== done $(date) ==="
