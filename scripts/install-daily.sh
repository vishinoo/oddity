#!/usr/bin/env bash
# Run scripts/daily-update.sh every morning (default 8:00) with launchd. If the Mac is asleep
# at that time, it runs when it wakes. Usage: scripts/install-daily.sh [hour] [minute]
#   remove: launchctl bootout gui/$(id -u)/com.oddity.daily && rm ~/Library/LaunchAgents/com.oddity.daily.plist
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.oddity.daily.plist"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.oddity.daily</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$ROOT/scripts/daily-update.sh</string></array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>${1:-8}</integer><key>Minute</key><integer>${2:-0}</integer></dict>
  <key>StandardOutPath</key><string>$ROOT/data/daily-update.log</string>
  <key>StandardErrorPath</key><string>$ROOT/data/daily-update.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/com.oddity.daily" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Scheduled daily at ${1:-8}:$(printf %02d "${2:-0}"). Log: $ROOT/data/daily-update.log"
