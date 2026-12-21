#!/usr/bin/env bash
# Start JARVIS automatically at login (macOS LaunchAgent).  Usage: scripts/autostart.sh [on|off]
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST=~/Library/LaunchAgents/com.jarvis.assistant.plist

if [ "${1:-on}" = "off" ]; then
  launchctl unload "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "JARVIS autostart disabled."
  exit 0
fi

mkdir -p ~/Library/LaunchAgents ~/.jarvis/logs
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.jarvis.assistant</string>
  <key>ProgramArguments</key><array><string>$DIR/jarvis.sh</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>StandardOutPath</key><string>$HOME/.jarvis/logs/stdout.log</string>
  <key>StandardErrorPath</key><string>$HOME/.jarvis/logs/stderr.log</string>
</dict></plist>
EOF
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "JARVIS will now start at login. Disable with: scripts/autostart.sh off"
