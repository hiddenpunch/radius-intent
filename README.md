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
                      + 실시간 판정 API (/api/screen, data-pipeline/live_screen.py 호출)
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

## 실시간 판정 (300개 밖의 주소)

- 300개에 없는 EOA 주소를 넣으면 `#/screen/<주소>` 에서 300개와 같은 코드(수집 → v6 점수 → 직접 근거 검증기 → 단계)로 지금 판정한다. 보통 5~20초, 아비트라지 거래가 많은 주소는 2분 가까이 걸린다. 사용법과 한도는 [docs/USER_MANUAL.md](docs/USER_MANUAL.md) 2.4-1절, 함수와 API 는 [docs/SPEC.md](docs/SPEC.md) 2.14~2.15절.
- **서버에 Alchemy 키가 있어야 한다.** 서버 프로세스가 `ALCHEMY_API_KEY` 환경 변수, `RADIUS_ENV_FILE`(키가 든 파일 경로), 저장소 루트 `.env` 순서로 찾는다. 키가 없으면 화면에 "서버에 Alchemy 키가 없습니다" 가 나오고 다른 화면은 그대로 동작한다.
- 운영 폴더(`radius-prod`)에는 지금 `.env` 가 없다. 운영자가 `radius-prod/.env`(권한 600, `ALCHEMY_API_KEY=…`)를 만들거나 서버 launchd plist 에 `ALCHEMY_API_KEY` 또는 `RADIUS_ENV_FILE` 을 넣어야 한다. 키는 레포에 넣지 않는다.
- 하루(UTC) 새 주소 200회 (`SCREEN_LIMIT`), 한 건 최대 10분 (`SCREEN_TIMEOUT`). 같은 주소는 같은 UTC 날 계산해 둔 결과를 돌려준다. 응답 캐시는 `site-server/state/live/` 에 쌓인다.

## 실시간 분석 (LLM 기준선)

- 거래 해시(66자)를 넣거나 실시간 판정 화면의 "LLM 분석(기준선) 보기" 를 누르면 Blockscout에서 최근 기록을 모으고 규칙을 돌린 뒤 Claude Sonnet(`claude -p`)으로 판정한다. 40~80초.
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
성공한 응답은 재사용한다. `pipeline.py`의 `BASE_RPC`는 로그·거래 목록 조회용
`--rpc`의 기본값(PublicNode)이다. 영수증·풀 정보는 별도 `--detail-rpc`의 기본값인
`https://mainnet.base.org`에서 읽는다. 임시 스크립트 없이 다음처럼 실행할 수 있다.

```bash
python3 data-pipeline/pipeline.py collect --include-pair \
  --rpc https://base-rpc.publicnode.com \
  --detail-rpc https://mainnet.base.org
```

기존 출력 디렉터리의 `manifest.json`에는 두 RPC 주소가 기록되어 재실행 때 설정이
일치해야 한다. 수집 RPC를 바꿔 새로 수집하려면 `--out`으로 새 디렉터리를 지정한다.
API 키가 URL에 들어 있는 RPC는 현재 요청 메타데이터·manifest·오류에 URL이 저장되므로
키 노출 방지 처리를 하기 전에는 이 옵션에 직접 넣지 않는다.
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

검토 기준은 [판정 기준 v2](data-pipeline/CRITERIA_v2.md)(`arbitrage-criteria-v2`)를 따른다.
2026-10-25 멘토 회신을 반영한 [Plan A·B 공통 작업 기록](data-pipeline/COMMON_WORK.md)에
초기 파라미터의 이유·포함·누락·검증 계획과 남은 작업을 정리했다.
`criteria_v2.evaluate`는 조건별 통과 여부와 근거 부족에 따른 보류를 반환하며 정답 라벨을 자동 생성하지 않는다.
v2 검토는 유형(`episode_type`), 수익원 분해 값, 연결 근거 Tx를 함께 기록하고,
`positive`는 `linkage_criteria_met`, `contemporaneous_price_gap`, `profit_from_price_gap`,
`alternative_explanations_reviewed` 네 항목을 모두 명시적으로 확인해야 한다.
v1 검토 기록은 그대로 보존된다. 근거 거래는 해당 사례에 속해야 하며, 검토 이력은 덮어쓰지 않는다.
`unknown`으로 재검토하면 평가 대상에서 빠진다. 이 절차는 사람 검토의 기록을
강제하는 것이며, 체크 표시 자체가 주장에 대한 독립적인 검증은 아니다.

수집 원문과 SQLite는 로컬 `output/`에 보관하고 git에서 제외한다.
코드·스키마·테스트는 공유하며, 사이트 배포용 JSON과 회사 제공 자료는 별도 출처로 관리한다.
이벤트 해석은 [Uniswap V3 공식 이벤트 정의](https://github.com/Uniswap/v3-core/blob/main/contracts/interfaces/pool/IUniswapV3PoolEvents.sol)를 참고했다.

### 양 체인 시점별 가격 (수익원 분해 입력)

```bash
python3 data-pipeline/prices.py            # 체인 간 사례의 각 거래 시각에 양 체인 풀 가격 수집
python3 data-pipeline/prices.py --offline  # 캐시만으로 재현
```

시각 t의 가격은 타임스탬프가 t보다 이른 마지막 블록 직후의 풀 상태이며, LP 수수료를 반영한
매수·매도 한계가격을 함께 기록한다(`price_observations`). 대상 풀은
[markets.json](data-pipeline/markets.json), 결과는
[price_snapshot_summary.json](data-pipeline/price_snapshot_summary.json)에 있다.
Ethereum 과거 상태는 `eth.drpc.org`, Base는 `mainnet.base.org`에서 읽는다.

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
검사에 필요한 근거가 부족하면 `additional_data_needed`와 누락 항목을 남긴다.
`evidence_supported`는 사람 검토 완료나 학습용 정답을 뜻하지 않는다.
`atomic_verification_summary.json`은 최초 4건 검증 시점의 기록이며,
최신 진행 상태는 아래 전체 사례 분석 결과를 따른다.

### 전체 35건 분석

```bash
python3 data-pipeline/analyze_cases.py
python3 data-pipeline/analyze_cases.py --offline
# 실패했던 제공자 요청도 다시 시도할 때
python3 data-pipeline/analyze_cases.py --retry-unavailable
python3 -m unittest discover -s data-pipeline -v
```

35건 모두 분석했으며 `not_analyzed`는 0건이다.
요약은 [case_analysis_summary.json](data-pipeline/case_analysis_summary.json),
원문 출처와 개별 결과는 로컬 `output/base-pilot/case_analysis.json`에 있다.

| 구분 | 분석 결과 | 남은 증거 |
| --- | --- | --- |
| Atomic 4건 | 기존 구조 검증에 주변 거래·청산 이벤트 검사를 추가. 실행 추적 3건 확보 및 원본 거래 대조 | 1건의 추적은 제공자 HTTP 408. 다른 지갑·다른 블록을 이용한 샌드위치와 미해석 이벤트는 별도 확인 필요 |
| 다중 스왑 비교 20건 | 해석한 토큰 경로에서 다단계·분할 경로 16건, 동일 방향 분할 매매 4건 | 미지원 프로토콜과 운영 의도는 확인되지 않아 비아비트라지 정답으로 사용하지 않음 |
| 체인 간 1건 | 동일 발신자, 16초 간격, 실제 토큰 수량 및 네이티브 자금 흐름 확인 | 양쪽 토큰의 경제적 동등성·변환 관계와 동시점 가격 차이 |
| 비교 주소 10개 | 원래 150개 블록 전체를 조회하여 발신 거래 492건의 빈도·호출 대상·메서드 분석 | 약 5분의 활동만으로 일반 사용자나 주소 전체의 비아비트라지 여부를 확정할 수 없음 |

Atomic의 샌드위치 검사는 같은 블록·같은 풀에서 같은 발신자의 반대 방향 매매가
다른 발신자의 같은 방향 매매를 감싸는 패턴에 한정되며 4건에서 해당 패턴은 없었다.
청산 검사는 Aave LiquidationCall, Compound Comet AbsorbDebt/AbsorbCollateral/BuyCollateral,
Morpho Blue Liquidate 이벤트 서명을 원본 로그에서 검사했고 해당 이벤트는 없었다.
모든 청산 프로토콜과 연결 지갑을 배제했다는 뜻은 아니다.
이벤트 정의는 [Aave](https://github.com/aave/aave-v3-core/blob/master/contracts/protocol/libraries/logic/LiquidationLogic.sol),
[Compound](https://github.com/compound-finance/comet/blob/main/contracts/CometMainInterface.sol),
[Morpho](https://github.com/morpho-org/morpho-blue/blob/main/src/libraries/EventsLib.sol)를 따른다.

확보한 실행 추적은 실패한 호출의 하위 경로를 제외하고, DELEGATECALL의 value를
별도 ETH 이동으로 중복 집계하지 않는다. 알려진 풀·토큰에서 구현체로 이어진
DELEGATECALL도 별도로 기록한다. 제공자 오류는 `unavailable_requests`에 기록하여
조회 실패와 실제로 결과가 없는 경우를 구분하며 오프라인에서도 재현한다.

체인 간 사례의 매수량은 15,203.053142, 매도량은 15,203으로 완전히 같지 않았다.
양쪽 토큰이 동등하다는 조건에서 실제 체결 단가 차이는 약 1.78108%이다.
이는 16초 간격의 체결 결과이며 동시점 가격 차이나 비용 차감 후 수익의 증명이 아니다.
비교 주소에는 약 5분 동안 150건, 191건을 보낸 주소도 있어 무작위 주소를
일반 사용자 정답으로 간주하지 않는다.

현재 `case_progress`는 구조·경로 근거 확인 24건, 분석 후 추가 증거 필요 11건이다.
분석 수행 여부와 정답 라벨 확정을 구분하며 `reviews`와 `evaluated_cases`는 0건이다.
회귀 테스트 23개와 전체 사례의 오프라인 재실행을 통과했다.

### 무작위 활동 EOA 선별 (담당자 제공 300개)

담당자가 준 최근 24시간 활동 EOA 300개를 PoC 규칙과 단순 자동화 지표로 훑어
"판정 나옴 / 판정 없음"으로 나누고, 담당자 검토용 대표 사례(각 5개)를 뽑는다.

```bash
# 레포 루트 .env 에 ALCHEMY_API_KEY 필요 (Base Mainnet 을 켠 Alchemy 앱)
python3 data-pipeline/screen_addresses.py radius-data/random300/addresses.txt
python3 -m unittest discover -s data-pipeline -p "test_screen_addresses.py"
```

- 주소 목록과 결과는 회사 데이터라 `radius-data/random300/`(레포 제외)에 둔다. 레포에는 대표 사례 주소를 앞 6자·끝 4자만 남긴 요약본 `data-pipeline/reports/random300_summary.md`만 올린다.
- Base Blockscout 공개 API는 자동 요청을 403으로 막고, Blockscout·Etherscan의 Base API는 유료 플랜 전용이라 Alchemy 무료 등급을 쓴다.
- Alchemy는 Base에서 내부 거래와 호출 함수 이름을 주지 않는다. 내가 보낸 거래에서 토큰이 오가면 swap 으로 근사하고, 기준 자산(WETH·USDC·USDbC·ETH)의 방향으로 매수·매도를 나눈다. 브리지 이름이 없어 규칙의 사이클(입금→매수→브리지)은 잡을 수 없다(평가 불가).
- 컨트랙트가 돌려준 ETH는 보이지 않아, 토큰만 나간 내 거래는 직전 블록과 해당 블록의 잔고 차이에 가스비를 더해 받은 ETH를 구하고 0보다 크면 매도로 본다. 주소당 최근 200건(`--eth-back-limit`)만 확인하고 그 밖은 미관측이다. 같은 블록에 다른 기록이 있으면 판단하지 않는다.
- 주소당 송신·수신 최근 1,000건을 받는다. 송신은 스왑 한 번에 2줄이라 수신보다 기간이 짧게 끝나므로, 짧은 쪽을 최대 5페이지 더 받아 기간을 맞춘다. 그래도 남는 앞부분은 공통 구간 밖으로 빼고(`common_start`, `cut_rows`), 위장 주소 접촉만 전체 수신으로 본다. 송신 기록이 7일 미만이면 "사람 행동에 가까움" 대신 판정 보류로 둔다.
- "판정 없음"은 비아비트라지 정답이 아니다. 담당자 검토 결과가 오기 전까지 어떤 판정도 정답으로 쓰지 않는다.

### 주소 선별 코드 리뷰 반영 v3

페이지 경계·decimals=0 처리를 수정하고 관측 신호와 아비트라지 검증을 분리했다.
[수정 기준, 오프라인 재계산 및 상세 PDF 생성 방법](data-pipeline/reports/SCREEN_REVIEW_v3.md)을 참고한다.
과거 요약 보고서는 당시 결과로 보존하며 신규 결과와 구분한다.

선정한 10건의 추가 원문 수집, 관측 부족 처리, 에피소드 검사표와 자동 검증 명령은
[v4 검사 기준 및 재현](data-pipeline/reports/SCREEN_REVIEW_v4.md)에 정리했다.

[그룹 점수·단계 판정·검토 라벨 평가(v5)](data-pipeline/reports/SCREEN_SCORING_v5.md):
반복성 및 EntryPoint 주소 일치 제외, 직접 근거 입력과 학습/검증 분할 평가 방법.

[보수적 판정·보류 포함 평가·자금 흐름 조사(v6)](data-pipeline/reports/SCREEN_REVIEW_v6.md):
검토 서술만으로 단계가 승격되지 않도록 수정하고, 10개 주소의 전송 이벤트를 원문 위치와 함께 내보냅니다. 경제적 근거 검증 및 실제 라벨을 이용한 보정은 아직 필요합니다.

### 멘토 회신 반영: 대표·비교 사례 v2 일괄 적용

```bash
python3 data-pipeline/apply_criteria.py
python3 -m unittest discover -s data-pipeline -q
```

공유한 캐시 발췌 입력만으로 Atomic 4건, POKT 1건, 단방향 분할 비교 2건을 재현한다.
[결과 문서](data-pipeline/CRITERIA_CASE_RESULTS.md)와 [JSON](data-pipeline/criteria_case_results.json)은
같은 계산 결과에서 생성된다. POKT는 수치 조건·동일 자산 근거 통과·대안 설명 검토 보류, Atomic은 구조 확인·수익원 검증 보류,
비교 사례는 반대 방향 다리 미확인·일반 매매 정답 보류로 표시한다.
[재현·진행 상태](data-pipeline/COMMON_WORK.md)에 원본 캐시 재추출 방법과 남은 작업을 기록했다.

### POKT 후속 동일 자산·복수 후보 검증

`verify_pokt_link.py`는 Lockbox 1:1 변환 코드·당시 설정과 Ethereum→Base VAA·소각/발행을
대조한다. `replay_pokt_candidates.py`는 제보된 매수 2건·매도 1건을 재현하며,
300초·10% 후보 2개 중 시간·수량 모두 가까운 하나를 선택한다. 동률·상충은 보류한다.
POKT의 동일 자산 근거는 확인됐지만 대안 설명 검토가 남아 최종 판정은 보류다.

```bash
python3 data-pipeline/verify_pokt_link.py           # 공유 근거 오프라인 재검증
python3 data-pipeline/replay_pokt_candidates.py    # 경쟁 후보 재현 (7일 전체 탐색 아님)
python3 data-pipeline/apply_criteria.py            # JSON·비교 문서 갱신
bash deploy/build.sh                             # 목록·상세·비교 화면 갱신
```

앞의 두 명령에 `--collect`를 붙이면 공개 원문을 수집한다. 검증 범위·Sourcify 부분 일치와
남은 한계는 [공통 작업 기록](data-pipeline/COMMON_WORK.md#6-2026-10-27-피드백-후속-작업)에 있다.

### 검증 화면(#/verify) 재생성

`#/verify`는 저장된 기대값과 저장된 시스템 결과를 비교만 한다. 분석 코드를 바꾸면
[재생성 순서와 출처 기록](mockup-data/VERIFY.md)대로 시스템 결과 → `export_screen_review.py` →
`apply_criteria.py` → `verify_expected.py` → `deploy/build.sh` → 테스트 순으로 다시 만든다.
결과 JSON 에 남은 생성 코드 SHA-256 이 현재 코드와 다르면 테스트가 실패한다.
