#!/bin/bash
# 서버가 정상 응답할 때까지 최대 15초 기다린다. 끝까지 안 되면 실패(1)로 끝낸다.
URL="${HEALTH_URL:-http://127.0.0.1:8791/api/quota}"
for _ in $(seq 1 15); do
  if body=$(curl -fsS --max-time 3 "$URL" 2>/dev/null); then
    echo "서버 정상: $body"
    exit 0
  fi
  sleep 1
done
echo "서버 확인 실패: $URL 에서 15초 동안 정상 응답이 없음" >&2
exit 1
