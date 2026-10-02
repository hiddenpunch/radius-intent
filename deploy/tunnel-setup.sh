#!/bin/bash
# radius.hiddenpunch.top 에 PoC 페이지(site/index.html)를 붙인다.
# 방식: 이 맥에서 정적 서버(127.0.0.1:8791)를 launchd로 상시 실행 + 기존 터널 hermes-connect 에 호스트 추가.
# 주의: 마지막에 cloudflared 를 재시작하므로 connect / nest-egg / medical-quiz 가 몇 초 끊긴다.
set -euo pipefail
SRC=/Volumes/CRUCIAL/cts/research/site
SITE="$HOME/Library/Application Support/radius-poc"   # 외장 볼륨 권한 문제를 피하려고 복사본을 서빙
PLIST=~/Library/LaunchAgents/com.radius-poc.web.plist
CFG=~/.cloudflared/config.yml
HOST=radius.hiddenpunch.top
PY=/opt/homebrew/bin/python3   # asdf shim은 launchd에서 동작하지 않음

# 0) 세션에서 띄운 임시 미리보기 서버 종료
[ -f /tmp/radius-site.pid ] && kill "$(cat /tmp/radius-site.pid)" 2>/dev/null || true
rm -f /tmp/radius-site.pid

# 1) 정적 서버를 launchd 로 상시 실행
mkdir -p "$SITE" && cp "$SRC"/*.html "$SITE"/
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.radius-poc.web</string>
  <key>WorkingDirectory</key><string>$SITE</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string><string>-m</string><string>http.server</string><string>8791</string>
    <string>--bind</string><string>127.0.0.1</string><string>--directory</string><string>$SITE</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/radius-poc.out.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/radius-poc.err.log</string>
</dict>
</plist>
EOF
plutil -lint "$PLIST"
launchctl bootout gui/$(id -u)/com.radius-poc.web 2>/dev/null || true
launchctl bootstrap gui/$(id -u) "$PLIST"
sleep 2
curl -sf -o /dev/null http://127.0.0.1:8791/ && echo "local server OK"

# 2) 터널 ingress 에 호스트 추가 (백업 후, 404 규칙 바로 앞에)
if ! grep -q "hostname: $HOST" "$CFG"; then
  cp "$CFG" "$CFG.pre-radius-$(date +%Y%m%d-%H%M)"
  python3 - "$CFG" "$HOST" <<'EOF'
import sys
p, host = sys.argv[1], sys.argv[2]
s = open(p).read()
anchor = "  - service: http_status:404"
assert anchor in s
s = s.replace(anchor, f"  - hostname: {host}\n    service: http://127.0.0.1:8791\n{anchor}")
open(p, "w").write(s)
EOF
fi
cloudflared tunnel ingress validate

# 3) DNS (터널을 가리키는 CNAME) 과 재시작
cloudflared tunnel route dns hermes-connect "$HOST" || true
launchctl kickstart -k gui/$(id -u)/com.cloudflare.cloudflared
sleep 5
curl -sI "https://$HOST" | head -1
