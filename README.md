# Intent · Base 주소·거래 조사 PoC

서울대 창의적 통합설계 2 · Radius 산학 과제의 PoC.
Base 주소나 거래 해시를 넣으면 무엇인지(판정), 누구와 연결됐는지(관계 그래프), 언제 무엇을 했는지(거래 기록)를 근거와 함께 보여준다.

배포: https://radius.hiddenpunch.top (이 맥에서 서버를 띄우고 cloudflared 터널로 연결)

## 구성

```text
mockup-data/    화면과 판정 규칙
  app_template.html   현재 앱 (주소·거래 페이지, 관계 그래프, 실시간 분석 화면)
  rules.js            규칙 6개 (사이클, 왕복 스왑, 같은 금액, 받아서 넘기기, 위장 주소, 24시간)
  build_mockup.py     데이터 + 규칙 + 템플릿 -> site/index.html
  *.json              공개 API(Blockscout)로 모은 주소 5개의 거래
  site_template.html  발표용 스토리 페이지 (site/story.html)
llm-baseline/   학습 전 기준선 실험 (규칙 vs LLM)
  build_packs.py      주소별 근거 묶음 생성
  run_llm.py          claude -p 로 판정 (구독 계정 사용)
  evaluate.py         참조 판정·규칙 일치, 안정성, 근거 실재 채점
  packs/ results/     실험 입력과 결과
site-server/
  server.py           정적 파일 + 실시간 분석 API (/api/analyze, /api/job, /api/quota)
site/           빌드 결과 (서버가 그대로 서빙)
deploy-radius.sh      터널에 radius.hiddenpunch.top 연결 (최초 1회)
deploy-radius-api.sh  상시 서버를 server.py 로 교체
```

## 빌드

```bash
cd mockup-data
python3 build_mockup.py ../site/index.html app_template.html
python3 build_mockup.py ../site/story.html site_template.html
```

빌드하면 서버를 재시작하지 않아도 바로 반영된다.

## 실시간 분석

- 검색창에 처음 보는 주소(42자)나 거래 해시(66자)를 넣으면 Blockscout에서 최근 기록을 모으고 규칙을 돌린 뒤 Claude Sonnet(`claude -p`)으로 판정한다. 40~80초.
- LLM 호출은 전체 100회 제한 (`site-server/state/usage.json`, `LLM_LIMIT` 환경변수). 같은 값은 저장된 결과를 돌려준다.
- 기록이 7일치보다 짧으면 규칙 판정은 보류로 표시한다.
- 서버 코드를 바꾼 뒤에는 `launchctl kickstart -k gui/$(id -u)/com.radius-poc.web`

## 기준선 실험 다시 돌리기

```bash
cd llm-baseline
python3 build_packs.py      # 근거 묶음 + 규칙 결과
python3 run_llm.py --runs 3 # 주소당 3회
python3 evaluate.py sonnet
```

## 데이터에 대해

- 주소 5개의 데이터는 공개 탐색기에서 직접 모은 것이다.
- Radius가 준 소량 샘플(`radius-data/`)은 레포에 넣지 않았다. 샘플이 없으면 도난 제보 주소 2개와 기준선의 B1·C1·C2는 빌드·실험에서 빠진다.
- 판정과 주소 라벨은 공개 데이터로 추정한 것이며 특정 개인이나 단체를 단정하지 않는다.
