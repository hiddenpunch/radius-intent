#!/bin/bash
# 빌드 → 발행용 파일(스크래치패드) + 로컬 미리보기(dist, 문자셋 추가) → 서버 보장
set -e
cd /Volumes/CRUCIAL/cts/research/mockup-data
OUT=/private/tmp/claude-501/-Volumes-CRUCIAL-cts/f43b8735-8b5b-42da-a21a-a488d18248ad/scratchpad/base-behavior-poc.html
python3 build_mockup.py "$OUT" >/dev/null
python3 - "$OUT" <<'PY'
import sys; s=open(sys.argv[1],encoding='utf-8').read(); js=s[s.rindex('<script>')+8:s.rindex('</script>')]; open('/tmp/poc.js','w').write(js)
PY
node --check /tmp/poc.js
{ printf '<!doctype html>\n<meta charset="utf-8">\n'; cat "$OUT"; } > dist/base-behavior-poc.html
if ! { [ -f /tmp/poc-port ] && curl -s -o /dev/null "http://127.0.0.1:$(cat /tmp/poc-port)/base-behavior-poc.html"; }; then
  P=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
  nohup python3 -m http.server $P --bind 127.0.0.1 --directory "$PWD/dist" >/tmp/poc-server.log 2>&1 &
  echo $! > /tmp/poc-server.pid; echo $P > /tmp/poc-port; sleep 1
fi
echo "OK http://127.0.0.1:$(cat /tmp/poc-port)/base-behavior-poc.html"
