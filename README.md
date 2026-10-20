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

**자동 반영:** `deploy/auto-release-install.sh` 를 한 번 실행해 두면 기덕 맥이 5분마다 `main` 을 확인하고, 바뀌었으면 `release.sh` 를 실행한다. 그래서 누구든 PR 을 `main` 에 머지하면 5분 안에 사이트에 반영된다.

- 실시간 분석이 돌고 있으면 그 회차는 건너뛰고 다음 확인 때 반영한다.
- 빌드나 서버 확인이 실패하면 다음 확인 때 다시 시도한다.
- 로그: `~/Library/Logs/radius-autodeploy.log`
- 끄기: `launchctl bootout gui/$(id -u)/com.radius-poc.autodeploy`
- 기덕 맥이 꺼져 있으면 반영되지 않는다.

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

## 자체 공개 데이터 수집과 증거 DB

`data-pipeline/pipeline.py`는 Python 표준 라이브러리만으로 공개 RPC를 읽고
`data-pipeline/output/base-pilot/evidence.sqlite`에 분석용 데이터를 저장한다.
첫 수집 결과는 [pilot_summary.json](data-pipeline/pilot_summary.json)에 기록했다.
2026-10-20 18:14:49~18:19:47 KST의 Base 150개 블록에서 대상 Swap 로그 4,266개를
확보했다. 검토 목록은 Atomic 후보 4건, 다중 스왑 비교 사례 20건,
비교용 주소 10개, 문서의 체인 간 거래 쌍 1건으로 총 35건이다.
이 중 확정 정답은 아직 0건이다.
기존 `mockup-data/events.json`과 `known_addresses.json`도 출처 해시와 함께 가져온다.
기존 주소 라벨은 `legacy_claims`의 미검토 주장으로 보존하며 정답으로 승격하지 않는다.
반올림된 과거 토큰 수량에서 정확한 원시 수량을 역산하지 않는다.

```bash
# 최초 수집: Base 확정 블록 150개, 다중 스왑 검토 사례 최대 24개,
# 비교용 주소 10개, 제공 문서의 Ethereum/Base 거래 쌍 원본
python3 data-pipeline/pipeline.py collect --include-pair

# 같은 명령은 저장된 manifest의 동일 구간을 재개한다.
# 캐시만으로 재현: 네트워크 요청 없이 DB와 검토 목록 갱신
python3 data-pipeline/pipeline.py collect --include-pair --offline

# 새 구간은 별도 디렉터리로 수집한다. 생략 시 최신 finalized 블록에서 역산.
python3 data-pipeline/pipeline.py collect --out data-pipeline/output/next-pilot \
  --blocks 150 --max-cases 24 --controls 10 --seed 20261021

python3 -m unittest discover -s data-pipeline -v
```

공개 RPC의 제한을 고려해 로그를 블록 하나씩 조회한다. 실패한 실행도 DB에 기록하고,
성공한 응답은 재사용한다. 기본적으로 로그는 PublicNode, 영수증·풀 정보는
Base 기본 RPC에서 읽는다. `--rpc`, `--detail-rpc`로 각각 다른 Base RPC를 지정할 수 있다.
Ethereum RPC에서 영수증을 반환하지 않으면 Blockscout의 거래 필드와 페이지별 로그를
사용한다. RPC 거래의 해시·블록·발신자·수신자·금액과 대조하고,
정규화된 영수증 필드의 `receipt_source_id`는 실제 탐색기 응답을 가리킨다.
원본 RPC 영수증을 확보한 것으로 표시하지 않는다.
같은 출력 디렉터리의 수집 범위·표본 설정은 바꿀 수 없으며 새 디렉터리를 사용한다.

| 파일 / 테이블 | 용도 |
|---|---|
| `manifest.json`, `runs` | 고정 블록 범위, 난수 시드, 수집 설정, 완료/실패 상태 |
| `responses/`, `sources` | 원본 RPC 응답, 요청, 조회 시각, SHA-256 |
| `blocks`, `transactions`, `logs` | 체인 ID, 블록 해시, 거래/로그 위치, 영수증 |
| `token_transfers`, `swaps` | 계약 주소, 이동 상대, 반올림 없는 정수 수량(TEXT) |
| `pool_metadata` | 해당 블록의 token0/token1 조회 근거. 공식 풀 인증과는 구별 |
| `legacy_events`, `legacy_claims` | 기존 데이터와 기존 주장, 원본 파일 해시와 품질 한계 |
| `cases`, `run_cases`, `reviews` | 검토 사례, 수집 실행과의 관계, 누적 검토 이력 |
| `summary.json`, `review_queue.json` | 수집 집계와 사람이 확인할 근거·누락 항목 |
| `review_template.json` | 검토 입력 양식. 작성 전 별도 파일로 복사 |

후보 탐색은 V2/V3와 동일한 Swap 이벤트 형식에 한정된다. 같은 거래에서 토큰 경로가
시작 자산으로 돌아오고 서로 다른 풀을 지나면 `atomic_candidate`, 그 외 다중 스왑은
`multi_swap_comparison`으로 저장한다. 후자도 비아비트라지 정답은 아니다.
경로 탐색은 로그 순서와 최대 4개 스왑에 한정되므로 콜백 안의 중첩 실행,
복잡한 분할 경로, V4 등은 놓칠 수 있다. 이벤트와 token0/token1 인터페이스만으로
공식 DEX 풀임을 보증하지 않으며, 팩토리 검증이 별도로 필요하다.

검토 사례는 발신 주소와 최상위 호출 대상마다 최대 3개씩 뽑는다. 이 제한은
표본 편중을 줄이기 위한 장치이며 독립 운영자 수를 뜻하지 않는다. 비교용 주소는
구간 내 균등 간격의 5개 블록에서 시스템 입금 거래를 제외한 고유 발신자 중
시드로 무작위 추출한다. 해당 블록의 거래 및 주소당 최대 3건의 영수증을 확보하며,
사람 여부나 장기 행동을 판단할 전체 이력은 아직 아니다.

**검토 후에만 정답으로 사용한다.** 생성되는 모든 사례의 초기 라벨은 `unknown`이다.
거래 내 경로의 수량 차이는 지갑 수익과 다르며, 체결 후 풀 가격은 거래 직전 가격의
증명이 아니다. 샌드위치·청산과의 구별, 거래 직전 시장 가격, 실제 자금 연결을
확인한 사람이 기준 버전·검토자·근거 거래·판정 이유를 작성해야 한다.
문서의 체인 간 거래 쌍도 원본 확보와 주장의 검증을 구분해 검토 대기로 둔다.

```bash
# review_template.json을 별도 reviews.json으로 복사해 실제 검토 결과 작성
python3 data-pipeline/pipeline.py review --reviews /path/to/reviews.json

# 검토 완료된 positive/negative만 평가에 사용
sqlite3 data-pipeline/output/base-pilot/evidence.sqlite \
  "SELECT kind,label,COUNT(*) FROM evaluated_cases GROUP BY kind,label;"
```

`positive` 검토는 `paired_trades`, `contemporaneous_price_gap`, `buy_low_sell_high`,
`alternative_explanations_reviewed` 네 항목을 모두 명시적으로 확인해야 한다.
근거 거래는 해당 사례에 속해야 하며, 검토 이력은 덮어쓰지 않는다.
`unknown`으로 재검토하면 평가 대상에서 빠진다. 이 절차는 사람 검토의 기록을
강제하는 것이며, 체크 표시 자체가 주장에 대한 독립적인 검증은 아니다.

수집 원문과 SQLite는 로컬 `output/`에 보관하고 git에서 제외한다.
코드·스키마·테스트는 공유하며, 사이트 배포용 JSON과 회사 제공 자료는 별도 출처로 관리한다.
이벤트 해석은 [Uniswap V3 공식 이벤트 정의](https://github.com/Uniswap/v3-core/blob/main/contracts/interfaces/pool/IUniswapV3PoolEvents.sol)를 참고했다.

### Atomic 후보의 근거 검증

```bash
python3 data-pipeline/verify_atomic.py
python3 data-pipeline/verify_atomic.py --offline
```

첫 4건 모두 성공한 거래, 풀 경계의 정확한 ERC20 이동 수량, 하나의 정산 주소,
공식 팩토리의 풀 등록, 거래 직전 가격 차이와 매매 방향을 확인했다.
결과 요약은 [atomic_verification_summary.json](data-pipeline/atomic_verification_summary.json),
상세 근거와 같은 블록 주변 거래는 로컬 `output/base-pilot/atomic_assessments.json`에 있다.

Uniswap은 토큰 쌍·수수료로, Aerodrome은 토큰 쌍·tick spacing으로 공식 팩토리에
등록된 풀을 조회한다. 배포 주소는
[Uniswap 공식 배포 목록](https://developers.uniswap.org/docs/protocols/v3/deployments/v3-base-deployments)과
[Aerodrome 공식 배포 목록](https://github.com/aerodrome-finance/slipstream#deployments)을 따른다.
가격은 대상 거래보다 앞선 같은 풀의 마지막 Swap에서 가져오고, 같은 블록에
앞선 Swap이 없으면 이전 블록의 slot0를 사용한다. 대상 거래 이후 가격을 쓰지 않는다.
표시되는 가격 차이는 거래 규모·수수료·가스비 차감 전 한계가격의 차이다.
Aerodrome의 동적 수수료는 블록 종료 시점 조회값이므로 거래 직전 수수료로 간주하지 않는다.

`case_assessments`에 자동 검증 결과를 저장하고, `case_progress`에서 분석 상태를 조회한다.
현재 `evidence_supported`(구조 근거 확인) 4건과 `not_analyzed`(미분석) 31건이다.
검사에 필요한 근거가 부족하면 `additional_data_needed`와 누락 항목을 남긴다.
`evidence_supported`는 사람 검토 완료나 학습용 정답을 뜻하지 않는다.
4건의 샌드위치·청산 여부, 실행 추적·네이티브 자금 흐름은 아직 확인하지 않았으며,
`reviews`와 `evaluated_cases`는 계속 0건이다.
