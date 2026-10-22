#!/bin/bash
# auto-release.sh 를 일정 간격(기본 300초)으로 실행하도록 launchd 에 등록한다. 기덕 맥에서 한 번만 실행.
# 사용: bash deploy/auto-release-install.sh [간격(초)]
# 끄기: launchctl bootout gui/$(id -u)/com.radius-poc.autodeploy
# 로그: ~/Library/Logs/radius-autodeploy.log
set -euo pipefail
PLIST=~/Library/LaunchAgents/com.radius-poc.autodeploy.plist
SCRIPT=/Volumes/CRUCIAL/cts/radius-prod/deploy/auto-release.sh   # 운영 폴더의 스크립트를 쓴다
INTERVAL="${1:-300}"
LOG="$HOME/Library/Logs/radius-autodeploy.log"

if [ ! -f "$SCRIPT" ]; then
  echo "운영 폴더에 auto-release.sh 가 없음. 이 변경을 main 에 머지하고 release.sh 를 한 번 실행한 뒤 다시 실행하세요." >&2
  exit 1
fi

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.radius-poc.autodeploy</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$SCRIPT</string></array>
  <key>StartInterval</key><integer>$INTERVAL</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
plutil -lint "$PLIST"
launchctl bootout gui/$(id -u)/com.radius-poc.autodeploy 2>/dev/null || true
sleep 1
launchctl bootstrap gui/$(id -u) "$PLIST"
echo "등록 완료: ${INTERVAL}초마다 main 을 확인합니다. 로그: $LOG"
