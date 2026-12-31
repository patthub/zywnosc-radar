#!/bin/sh
# Włącza codzienną aktualizację bazy o 7:30 (macOS, launchd). Wyłączenie: ./codziennie.sh stop
set -eu
cd "$(dirname "$0")"
label=io.github.patthub.zywnosc-radar
plist="$HOME/Library/LaunchAgents/$label.plist"
launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
if [ "${1:-}" = stop ]; then rm -f "$plist"; echo "Wyłączono."; exit 0; fi
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cat > "$plist" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array>
    <string>$(command -v uv)</string><string>run</string><string>--directory</string><string>$PWD</string><string>prawo.py</string>
  </array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>30</integer></dict>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/zywnosc-radar.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/zywnosc-radar.log</string>
</dict></plist>
XML
launchctl bootstrap "gui/$(id -u)" "$plist"
echo "Włączono: codziennie o 7:30. Dziennik: ~/Library/Logs/zywnosc-radar.log"
