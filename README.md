# Intent · Base 주소·거래 조사 PoC

서울대 창의적 통합설계 2 · Radius 산학 과제의 PoC.
Base 주소나 거래 해시를 넣으면 무엇인지(판정), 누구와 연결됐는지(관계 그래프), 언제 무엇을 했는지(거래 기록)를 근거와 함께 보여준다.

배포: https://radius.hiddenpunch.top (기덕 맥에서 서버를 띄우고 cloudflared 터널로 연결)

## 구성

```text
mockup-data/          화면과 판정 규칙
  app/                현재 앱. 빌드 때 shell.html + styles.css + js/*.js(이름순)를 합친다
    js/00-core.js     공통 함수, 데이터 준비, 검색, 사이드바
    js/10-router.js   주소(#/a/..), 거래(#/tx/..), 실시간(#/live/..), 비교(#/compare)
    js/20-home.js ... 화면별 코드 (홈, 주소, 거래, 실시간 분석, 비교, 관계 그래프)
  rules.js            규칙 6개 (사이클, 왕복 스왑, 같은 금액, 받아서 넘기기, 위장 주소, 24시간)
  build_mockup.py     데이터 + 규칙 + 앱 -> site/index.html
  site_template.html  발표용 스토리 페이지 (site/story.html)
  *.json              공개 API(Blockscout)로 모은 주소 5개의 거래
llm-baseline/         학습 전 기준선 실험 (규칙 vs LLM)
site-server/server.py 정적 파일 + 실시간 분석 API (/api/analyze, /api/job, /api/quota)
deploy/               빌드·배포 스크립트 (아래)
```

`site/` 는 빌드 결과라 레포에 넣지 않는다.

## 같이 개발하기

- `main` 에 직접 push 하지 않는다. 브랜치를 만들고 PR로 머지한다.
- 화면은 `mockup-data/app/` 아래 파일을 고친다. 한 화면은 한 파일에 있어서 서로 다른 화면을 고치면 충돌이 거의 없다.
- 로컬에서 확인:

```bash
bash deploy/build.sh                                   # site/ 빌드
PORT=8792 python3 site-server/server.py               # http://127.0.0.1:8792
```

- 로컬 서버의 실시간 분석은 각자 PC의 `claude` CLI 로그인으로 돌고, 사용량도 각자 폴더(`site-server/state/`)에 따로 쌓인다. 공개 사이트의 100회는 시연용으로 아껴 둔다.
- Radius 샘플은 레포에 없다. 팀 구글 드라이브의 `base-sampling-package.zip` 을 `radius-data/pkg/` 에 풀면 도난 제보 주소 2개와 기준선 B1·C1·C2가 같이 빌드된다. 없으면 그 부분만 빠진다.

## 배포 (기덕 맥에서만)

개발 폴더(`/Volumes/CRUCIAL/cts/research`)와 운영 폴더(`/Volumes/CRUCIAL/cts/radius-prod`)를 나눈다. 운영 폴더는 `main` 만 받는다.

```bash
bash deploy/setup-prod.sh    # 최초 1회: 운영 폴더 생성, 빌드, 상시 서버를 운영 폴더로 전환
bash deploy/release.sh       # PR 머지 후: main 받아서 빌드하고 서버 재시작
```

`deploy/tunnel-setup.sh` 는 터널에 도메인을 붙이는 최초 설정, `deploy/server-install.sh` 는 상시 서버(launchd) 등록이다.

## 실시간 분석

- 처음 보는 주소(42자)나 거래 해시(66자)를 넣으면 Blockscout에서 최근 기록을 모으고 규칙을 돌린 뒤 Claude Sonnet(`claude -p`)으로 판정한다. 40~80초.
- LLM 호출은 전체 100회 제한 (`LLM_LIMIT`). 같은 값은 저장된 결과를 돌려준다.
- 기록이 7일치보다 짧으면 규칙 판정은 보류로 표시한다.

## 기준선 실험 다시 돌리기

```bash
cd llm-baseline
python3 build_packs.py      # 근거 묶음 + 규칙 결과 (Radius 샘플 필요)
python3 run_llm.py --runs 3 # 주소당 3회
python3 evaluate.py sonnet
```

## 데이터에 대해

- 주소 5개의 데이터는 공개 탐색기에서 직접 모은 것이다.
- Radius가 준 샘플은 회사 데이터라 레포에 올리지 않는다 (`.gitignore` 로 막아 둠).
- 판정과 주소 라벨은 공개 데이터로 추정한 것이며 특정 개인이나 단체를 단정하지 않는다.

## 피드백 반영 분석·검증

[실행 방법, 판정 기준, 데이터 요청 규모와 AI 설계](llm-baseline/AUDIT.md).
공개 이력은 `python3 llm-baseline/audit_pipeline.py`, 제공 패키지는
`python3 llm-baseline/audit_package.py --package <base-sampling-package 경로>`로 재검증한다.
회사 자료에서 생성한 결과는 git 제외 경로 `llm-baseline/audit-output/`에 저장한다.
