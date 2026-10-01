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

# 레포에 없는 것: Radius 샘플, LLM 사용량·캐시 (개발 폴더에서 한 번 복사)
[ -d "$PROD/radius-data" ] || cp -R "$DEV/radius-data" "$PROD/radius-data"
mkdir -p "$PROD/site-server/state"
cp -n "$DEV"/site-server/state/* "$PROD/site-server/state/" 2>/dev/null || true

bash "$PROD/deploy/build.sh" "$PROD"
bash "$PROD/deploy/server-install.sh" "$PROD/site-server"
