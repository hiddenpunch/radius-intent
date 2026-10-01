#!/bin/bash
# main 에 머지된 변경을 운영 사이트에 반영한다.
set -euo pipefail
PROD=/Volumes/CRUCIAL/cts/radius-prod
git -C "$PROD" checkout -q main
git -C "$PROD" pull -q --ff-only
bash "$PROD/deploy/build.sh" "$PROD"
launchctl kickstart -k gui/$(id -u)/com.radius-poc.web   # server.py 변경 반영
sleep 2
curl -s http://127.0.0.1:8791/api/quota && echo
git -C "$PROD" log --oneline -1
