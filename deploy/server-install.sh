#!/bin/bash
# radius.hiddenpunch.top 상시 서버를 "정적 파일 + 실시간 LLM 분석" 서버로 바꾼다.
# 터널·DNS 는 그대로 두고 127.0.0.1:8791 에서 도는 프로그램만 <운영 폴더>/site-server/server.py 로 교체.
# 사용: bash deploy/server-install.sh [site-server 경로]
# LLM 호출은 전체 100회 제한 (site-server/state/usage.json 에 누적).
set -euo pipefail
PLIST=~/Library/LaunchAgents/com.radius-poc.web.plist
PY=/Users/gideok/.asdf/installs/python/3.13.7/bin/python3
SRV="${1:-/Volumes/CRUCIAL/cts/radius-prod/site-server}"   # 운영 폴더의 site-server

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.radius-poc.web</string>
  <key>WorkingDirectory</key><string>$SRV</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>$SRV/server.py</string></array>
  <key>EnvironmentVariables</key>
  <dict><key>PORT</key><string>8791</string><key>LLM_LIMIT</key><string>100</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/radius-poc.out.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/radius-poc.err.log</string>
</dict>
</plist>
EOF
plutil -lint "$PLIST"
launchctl bootout gui/$(id -u)/com.radius-poc.web 2>/dev/null || true
sleep 1
launchctl bootstrap gui/$(id -u) "$PLIST"
bash "$(dirname "$0")/health.sh"
# 공개 주소는 참고용으로만 출력 (터널 쪽 문제는 이 스크립트 범위 밖)
curl -s -o /dev/null -w "공개 주소 응답 %{http_code}\n" --max-time 10 https://radius.hiddenpunch.top/ || echo "공개 주소 확인 안 됨"
