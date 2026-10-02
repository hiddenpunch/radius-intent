#!/bin/bash
# 운영 폴더를 개발 폴더와 분리한다 (최초 1회).
# 운영 폴더는 main 만 받고, 사이트는 이 폴더에서 빌드·서빙한다.
set -euo pipefail
REPO=https://github.com/hiddenpunch/radius-intent.git
DEV=/Volumes/CRUCIAL/cts/research
PROD=/Volumes/CRUCIAL/cts/radius-prod

[ -d "$PROD/.git" ] || git clone "$REPO" "$PROD"
git -C "$PROD" checkout -q main
git -C "$PROD" pull -q --ff-only

# 레포에 없는 Radius 샘플은 개발 폴더에서 복사
[ -d "$PROD/radius-data" ] || cp -R "$DEV/radius-data" "$PROD/radius-data"
mkdir -p "$PROD/site-server/state"

# 1) 빌드를 먼저 끝낸다 (이 동안 기존 서버는 계속 서비스)
bash "$PROD/deploy/build.sh" "$PROD"

# 2) 지금 서버가 운영 폴더가 아니면: 기존 서버를 멈춘 뒤 최종 사용량·캐시를 덮어써 옮긴다.
#    이미 운영 폴더로 전환된 뒤 다시 실행하면 이 단계는 건너뛰어 운영 상태를 보존한다.
PLIST=~/Library/LaunchAgents/com.radius-poc.web.plist
CUR=$(plutil -extract WorkingDirectory raw "$PLIST" 2>/dev/null || true)
if [ "$CUR" != "$PROD/site-server" ]; then
  launchctl bootout gui/$(id -u)/com.radius-poc.web 2>/dev/null || true
  if [ -n "$CUR" ] && [ -d "$CUR/state" ]; then
    cp -Rp "$CUR/state/." "$PROD/site-server/state/"
  fi
fi

# 3) 운영 폴더로 서버 등록 (정상 응답을 확인하지 못하면 실패로 끝남)
bash "$PROD/deploy/server-install.sh" "$PROD/site-server"
