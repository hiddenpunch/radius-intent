#!/bin/bash
# main 이 바뀌었으면 운영 사이트에 반영한다. launchd 가 5분마다 실행한다 (auto-release-install.sh).
# 실시간 분석이 돌고 있으면 재시작으로 끊기지 않게 이번에는 건너뛰고 다음 확인 때 반영한다.
# 확인만 하려면: DRY_RUN=1 bash deploy/auto-release.sh
set -euo pipefail
export PATH="/Users/gideok/.asdf/installs/python/3.13.7/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
PROD=/Volumes/CRUCIAL/cts/radius-prod
MARK="${MARK:-$PROD/.last-deploy}"   # 마지막으로 반영에 성공한 커밋 (레포에는 안 들어감)
QUOTA_URL="${QUOTA_URL:-http://127.0.0.1:8791/api/quota}"
LOCK=/tmp/radius-auto-release.lock
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

find "$LOCK" -maxdepth 0 -mmin +30 -exec rmdir {} \; 2>/dev/null || true   # 비정상 종료로 남은 잠금 정리
mkdir "$LOCK" 2>/dev/null || { log "이전 실행이 아직 진행 중이라 건너뜀"; exit 0; }
trap 'rmdir "$LOCK"' EXIT

git -C "$PROD" fetch -q origin main
remote=$(git -C "$PROD" rev-parse origin/main)
last=$(cat "$MARK" 2>/dev/null || git -C "$PROD" rev-parse HEAD)
[ "$remote" = "$last" ] && exit 0   # 바뀐 게 없으면 조용히 끝낸다

running=$(curl -fsS --max-time 3 "$QUOTA_URL" 2>/dev/null \
  | python3 -c 'import json, sys; print(json.load(sys.stdin).get("running", 0))' 2>/dev/null || echo 0)
if [ "$running" != "0" ]; then
  log "실시간 분석 ${running}건 진행 중이라 다음 확인 때 반영 (${remote:0:7})"
  exit 0
fi

log "반영 시작: ${last:0:7} -> ${remote:0:7}"
if [ "${DRY_RUN:-0}" = "1" ]; then log "DRY_RUN 이라 release.sh 는 실행하지 않음"; exit 0; fi
bash "$PROD/deploy/release.sh"   # 성공하면 release.sh 가 .last-deploy 를 남긴다. 실패하면 다음 확인 때 다시 시도
log "반영 완료"
