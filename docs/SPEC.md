# 상세 명세: 함수·인터페이스·파라미터

기준 커밋 `b68e20d`. 이 문서는 코드를 옮겨 붙이지 않고, 각 단계가 무엇을 받아 무엇을 내는지와 판정에 쓰는 값을 적는다.
함수 이름과 인자는 코드의 시그니처를 그대로 적었다. 파일 경로는 저장소 루트 기준이다.
주소와 거래 해시는 `0x1234…abcd` 처럼 앞뒤만 적는다. 코드에 상수로 들어 있는 프로토콜 컨트랙트도 같은 방식으로 줄여 적는다.

사용법(화면 읽는 법, 다시 돌리는 법)은 [USER_MANUAL.md](USER_MANUAL.md), 정답 라벨 작성법은 [LABEL_GUIDE.md](LABEL_GUIDE.md) 에 있다.

## 용어

| 용어 | 뜻 |
| --- | --- |
| EOA | 개인 키로 거래를 보내는 일반 주소. 컨트랙트 주소와 구분한다 |
| 아비트라지 | 같은 자산을 서로 다른 시장에서 사고팔아, 시장 사이 가격 차이에서 수익을 내는 거래 |
| 에피소드 | 아비트라지 여부를 판단하는 단위. 직접 근거 검증기에서는 거래 1건이다 |
| 주소 선별 | 주소의 전송 이력만 보고 자동화 정도를 점수로 매겨 단계를 붙이는 1단계. 아비트라지를 확정하지 않는다 |
| 직접 근거 검증기 | 거래 1건의 영수증 원문(로그)으로 아비트라지 필수 근거 7개를 확인하는 2단계 (`direct_evidence.py`) |
| 필수 근거 7개 (GATES) | 성공한 실행, 서로 다른 시장, 같은 자산·수량, 전체 자금 흐름, 순수익, 가격차 수익원, 대안 설명. 주소 선별과 직접 근거 검증기가 쓰는 항목이다. 판정 기준 v2 의 조건과는 다르다 |
| 판정 기준 v2 | 매수·매도 짝(체인 간 포함)의 손익을 가격차·시간·실행 성분으로 나눠 아비트라지 후보인지 보는 규칙 (`criteria_v2.py`) |
| 수치 조건 | 판정 기준 v2 의 수치 검사 6개 = 판정 조건 4개(가격차 비중, 대응 매수·매도 간격, 순포지션 변화, 비용 조건) + 연결 범위 조건 2개(연결 시간창, 수량 허용 오차) |
| 근거 조건 | 판정 기준 v2 에서 사람이나 다른 단계가 True/False/None 으로 채우는 항목 6개 (`evidence_keys()`) |
| PoC 규칙 엔진 | `mockup-data/rules.js`. 전송 이력에 규칙 6개(R1~R6)를 적용하는 시범 엔진. 정답 기준이 아니다 |
| 판단 보류 (hold) | 판정 기준 v2 또는 직접 근거 검증기에서 근거가 다 확인되지 않아 결론을 내지 않은 상태 |
| 판정 보류 (pending_data) | 주소 선별에서 매도 관측이 부족해 단계를 정하지 않은 상태. hold 와 다른 상태다 |
| 원문 캐시 | RPC 응답을 바이트 그대로 저장한 파일. `--offline` 실행은 이 파일만 읽는다 |
| 기업 담당자가 알려 준 EOA 5개 | Radius 담당자가 아비트라지 예시로 준 주소 5개 (`radius-data/known_arb5`) |

같은 컨트랙트를 호출한 여러 EOA 를 이 문서에서 "같은 틀(frame)"로 묶는 경우가 있다. 이는 분석 단위일 뿐이고, 같은 운영자로 확인했다는 뜻이 아니다.

## 1. 전체 흐름

```
수집 -> 주소 선별(v6 점수) -> 직접 근거 검증 -> 판정 기준 v2 -> 화면
```

| 단계 | 입력 | 처리 | 출력 | 파일 |
| --- | --- | --- | --- | --- |
| 1. 수집 | 주소 목록 (`addresses.txt`, 줄마다 주소 1개) | Alchemy `alchemy_getAssetTransfers` 로 송신·수신 전송을 고정 종료 블록까지 받고, 매도 후보는 블록 전후 잔고로 받은 ETH 를 추정 | 주소별 원문 `raw/<주소>.json`, `results.json`, 가린 요약 `masked-summary.md` | `data-pipeline/screen_addresses.py` |
| 2. 주소 선별 | 1단계 `results.json`, 선정 10건 원문, 기준 문서 | 규칙 엔진 결과로 3개 항목 점수를 매기고 단계를 붙임. 선정 10건은 자금 흐름과 순증가 원문 검사를 덧붙임 | `review_report.json`, CSV, PDF, 검사표 | `screen_checks.py`, `screen_scoring.py`, `screen_flows.py`, `build_screen_report.py` |
| 3. 직접 근거 검증 | 대상 목록 (`targets_*.json`) 또는 거래 해시 목록 | 거래마다 영수증·직전 블록 상태·잔고를 받아 필수 근거 7개를 판정하고 5개 상태 중 하나를 붙임 | `results.json` 또는 `predictions.json`, `masked-summary.md`, 원문 캐시 | `data-pipeline/direct_evidence.py` |
| 3-1. 정답셋 후보 | 공개 블록 구간 3개 | 검증기와 무관한 규칙으로 거래를 골라 빈 라벨 시트를 만듦 | `candidates.json`, `tx_hashes.txt`, `label_sheet.csv` | `data-pipeline/collect_answer_set.py` |
| 3-2. 정답셋 평가 | 정답셋 `predictions_v2.json`(+ v1 `predictions.json`), 독립 라벨·재판정 CSV, 300개 주소 `results.json`(v2, v1), 2차 블라인드 키·라벨 | 최종 라벨(재판정이 우선)과 검증기 상태를 대조해 정밀도·재현율·신뢰구간 계산, v1·v2 나란히((a) 전체, (b) 재판정 58건 밖), 새로 검증한 300개 주소 거래의 라벨러 일치율 | `mockup-data/answer_set_eval.json` | `data-pipeline/evaluate_answer_set.py`, `data-pipeline/build_blind_v2.py` |
| 4. 판정 기준 v2 | 사례 입력 `criteria_case_inputs.json` | 매수·매도 짝을 고르고(`link_candidates`), 손익을 나눠(`decompose`) 수치 조건과 근거 조건을 평가 | `criteria_case_results.json`, `CRITERIA_CASE_RESULTS.md` | `apply_criteria.py`, `criteria_v2.py`, `link_candidates.py`, `prices.py` |
| 5. 화면 | 위 산출물 JSON | 사이트용 JSON 으로 옮기고, 기대값을 따로 계산해 대조한 뒤 한 HTML 파일에 넣음 | `mockup-data/screen_review.json`, `mockup-data/verify_expected.json`, `site/index.html` | `mockup-data/export_screen_review.py`, `verify_expected.py`, `build_mockup.py`, `deploy/build.sh` |

단계 사이의 연결:

- 주소 선별은 직접 근거 검증기 결과(`results.json`)를 `--direct-evidence` 로 받을 때만 아비트라지 단계(`arbitrage_episode`, `arbitrage_strong`)를 쓴다. 넣지 않으면 두 단계는 구조상 0개다.
- 판정 기준 v2 는 직접 근거 검증기의 가격차 비중 기준값(`min_price_gap_share`)을 공유한다. 검증기는 이 값을 `criteria_v2.THRESHOLDS` 에서 읽는다.
- 실시간 판정(`data-pipeline/live_screen.py`, 2.14)은 300개 밖의 주소 하나에 1~3단계와 5단계 내보내기를 같은 함수로 이어서 실행한다.
- 정답셋 선정은 검증기의 순환 탐색·근거·상태를 쓰지 않는다. 스왑 이벤트 해석(`Verifier.decode_swaps`)만 같은 함수를 쓴다.

## 2. 모듈별 명세

### 2.1 `data-pipeline/screen_addresses.py` (버전 `address-screen-v5-scoring`)

주소마다 전송 이력을 받아 PoC 규칙 엔진과 보조 신호를 돌리고, 선별 점수를 붙여 `results.json` 을 만든다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `env_key(name)` | 환경 변수 이름 | 문자열 또는 없음 | 환경 변수, 없으면 저장소 루트 `.env` 에서 읽는다. `RADIUS_ENV_FILE` 은 보지 않는다 |
| `Alchemy(key)` | API 키 | 객체 | Base 메인넷 Alchemy 호출기 |
| `Alchemy.call(self, method, params)` | JSON-RPC 메서드, 인자 | `result` 값 | 요청 간격 0.4초, 최대 6회 시도, 실패 시 3·(시도+1)초 대기. 권한 거부(403)면 종료 |
| `Alchemy.transfers(self, addr, direction, page_key=None)` | 주소, `from`/`to`, 페이지 키 | (전송 목록, 다음 페이지 키) | `alchemy_getAssetTransfers`, 범주 external·erc20, 한 페이지 1,000건 |
| `Alchemy.batch(self, requests)` | (메서드, 인자) 목록 | 결과 목록 | 여러 요청을 한 번에 보냄. 하나라도 실패하면 재시도 |
| `stamp(t)` | 전송 1건 | 시각 문자열 | 블록 시각을 비교용 문자열로 |
| `oldest(ts)` | 전송 목록 | 시각 | 목록에서 가장 오래된 시각 |
| `fetch(al, addr, raw_dir, eth_back_limit=200)` | 호출기, 주소, 원문 폴더, 매도 후보 상한 | 원문 dict | 송신·수신 첫 페이지를 받고, 더 최근까지만 받은 쪽을 최대 5페이지 더 받는다. 논스와 잔고 보충까지 원문 파일에 저장 |
| `is_sell_candidate(r)` | 행 1개 | bool | ETH 를 받을 것으로 보이는 토큰 송신(매도 후보)인지 |
| `fill_eth_back(al, d, limit, checkpoint=lambda: None)` | 호출기, 원문, 상한, 중간 저장 함수 | 새로 구한 값이 있으면 True | 매도 후보가 받은 ETH = (해당 블록 잔고 - 직전 블록 잔고) + 가스비. 같은 블록에 다른 이동이 있으면 `ambiguous`, 요청 실패면 `unavailable`, 계산되면 `estimated` |
| `common_start(d)` | 원문 | 시각 또는 없음 | 송신·수신 중 잘린 쪽의 가장 오래된 시각. 이 시각 이후만 쓴다 |
| `raw_value(t)` | 전송 1건 | 원시 수량 | 소수점 적용 전 정수 수량 |
| `to_rows(d)` | 원문 | 행 목록 | 규칙 엔진 입력 형식(`t`, `out`, `ok`, `m`, `wei`, `tok`, `peer` 등)으로 변환 |
| `extra_flags(rows, d)` | 행, 원문 | 신호 dict | `high_frequency`(하루 송신 최대 100건 이상), `one_contract_repeat`(송신 20건 이상 중 한 상대 80% 이상), `same_token_gain` 등 |
| `reasons(res)` | 주소 결과 | (코드, 문장) 목록 | 화면에 보일 판정 이유 |
| `screen(addr, d)` | 주소, 원문 | 주소 결과 dict | 공통 구간 행에 규칙 엔진을 돌린다. 행이 없으면 `pending_data` 와 "완전한 공통 구간 이력 없음" |
| `pick_representatives(results, k=5)` | 결과 목록 | 대표 주소 | 요약 문서용 대표 선택 |
| `summary_md(results, reps, errors=0, mask=False)` | 결과, 대표, 오류 수, 가림 여부 | Markdown 문자열 | `mask=True` 면 주소를 줄여 적는다 |
| `main()` | 명령행 | 파일 | 아래 CLI |

CLI: `screen_addresses.py [addresses] [--out DIR] [--limit N] [--public-summary PATH] [--eth-back-limit N] [--offline] [--workers N]`.
기본값은 `addresses=radius-data/random300/addresses.txt`, `--out radius-data/random300`, `--public-summary data-pipeline/reports/random300_summary.md`(Git 추적 파일), `--eth-back-limit 200`, `--workers 1`.
주소별 실패는 `group="error"` 로 남기고 나머지를 계속한다.

규칙 엔진 호출: `llm-baseline/build_packs.rule_results(rows, name, detail=True)` 가 node 로 `llm-baseline/run_rules.js` 를 실행하고, 이 파일이 `mockup-data/rules.js` 를 불러온다.
Alchemy 응답에는 함수·컨트랙트 이름이 없어 R1 cycle 의 브리지 식별이 참이 될 수 없다. 그래서 결과의 `unevaluable` 에 `cycle (브리지 식별 불가)` 를 적는다.

### 2.2 `data-pipeline/screen_flows.py`

선정 10건의 원문 캐시에서 한 단계(1-hop) 전송 흐름을 정리한다. 소유자 추정이나 다단계 추적은 하지 않는다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `investigate(raw, source_path)` | 주소 원문 dict, 원문 파일 경로 | `edges`, `top_counterparties` 등 dict | 전송마다 원문 위치(`/out/N`, `/in/N`)를 붙인 간선. 같은 거래의 in/out 중복만 제거. 상대 상위 5개 |

### 2.3 `data-pipeline/screen_checks.py` (버전 `screen-checks-v1`)

주소 결과에서 매매 교대 검사의 상태와, 아직 확인하지 않은 필수 근거 7개를 만든다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `inspect(result)` | 주소 결과 (`flags`, `rules`, `eth_back_coverage` 필요) | `trade_check`, `arbitrage_gates`(7개 모두 `pending`), `analysis_level` 등 | 매도 후보에 `unobserved`/`ambiguous`/`unavailable`/`source_missing` 이 하나라도 있으면 `insufficient_observation`. 전환율이 50% ±1%p 안이면 `near_switch_boundary=True` |

`THRESHOLDS` 중 `inspect` 가 실제로 쓰는 값은 `trade_*` 3개뿐이다. 나머지는 결과에 함께 적어 두는 사본이고, 실제 판정은 `screen_addresses.py:289,291` 과 `rules.js:67` 에서 한다.

### 2.4 `data-pipeline/screen_scoring.py` (버전 `grouped-score-v2`)

자동화 보조 점수(0~3점)를 계산하고 주소 단계를 정한다. 아비트라지 단계는 직접 근거 검증기 결과로만 열린다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `direct_episodes(direct, address)` | 검증기 `results.json` dict, 주소 | 인정한 에피소드 목록 | 검증기 버전이 `direct-evidence-v1` 또는 `direct-evidence-v2`(`DIRECT_VERSIONS`) 이고, 이 주소가 보낸 거래이며, 필수 근거 7개가 모두 `met` 이고 각 근거에 원문 위치가 있는 거래만 인정. 상태와 근거가 어긋나면 오류 |
| `validated_episodes(review, address, direct=None)` | 검토자 입력, 주소, 검증기 결과 | 에피소드 목록 | 검토자 입력의 형식은 검사하지만 승격에는 쓰지 않는다. 항상 `direct_episodes` 결과를 돌려준다 |
| `score(result, review=None, config=None, direct=None)` | 주소 결과, 검토 입력, 가중치 설정, 검증기 결과 | `scoring` dict (`components`, `score`, `level`, `label` 등) | 아래 점수와 단계 규칙 |
| `apply(result, review=None, config=None, direct=None)` | 같음 | 없음 (결과를 고침) | `scoring`, `group`, `assessment` 를 채우고 `arbitrage_status='unverified'` 로 둔다 |

점수 항목 (각 0~1점, 가중치 기본 1):

- 활동 (`activity`): 하루 송신 100건 이상인 날이 2일 이상이거나 R6 allday 가 걸리면 1점. 100건 이상인 날이 1일이면 0.5점. 아니면 0점.
- 상대 집중 (`concentration`): `one_contract_repeat` 이고 최다 상대가 ERC-4337 EntryPoint 공식 주소(v0.6 `0x5ff1…2789`, v0.7 `0x0000…a032`, v0.8 `0x4337…f108`)가 아니면 1점.
- 매매 교대 (`alternating_trades`): R2 roundtrip 이 걸리고 매도 관측 부족이 아니면 1점.

단계는 위에서부터 처음 맞는 것으로 정한다.

```python
if len(independent)>=2 and total>=threshold and not incomplete:
    level,label='arbitrage_strong','아비트라지 봇 정황 강함 (직접 근거 검증기 기반)'
elif independent:
    level,label='arbitrage_episode','아비트라지 에피소드 근거 충족 · 봇 여부 보류'
elif incomplete:
    level,label='pending_data','판정 보류 · 매도 관측 부족'
elif total>=threshold:
    level,label='automation_suspect','자동화 의심'
else:
    level,label='insufficient','근거 부족'
```

`independent` 는 거래 해시가 서로 겹치지 않는 인정 에피소드, `incomplete` 는 `trade_check.status=='insufficient_observation'` 이다.

### 2.5 `data-pipeline/build_screen_report.py`

300개 주소 결과와 선정 10건 원문을 합쳐 재검토 보고서 묶음을 만든다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `load(path)` | JSON 경로 | dict | |
| `reference_cases(path)` | 이전 문서 상세 (`source_detail.txt`) | 사례 10개 | 주소가 정확히 10개, 중복 없음이 아니면 오류 |
| `assemble(all_path, selected_dir, reference, episode_reviews=None, direct=None)` | 전체 결과, 선정 폴더, 이전 사례, 검토 입력, 검증기 결과 | 보고서 dict | 선정 10건을 다시 선별하고 `fund_flow`, `gain_audit` 를 붙인다. 순증가 원문 검사 결과로 첫 근거(성공 실행)를 `met`, 마지막 근거(대안 설명)를 `alternative_observed` 로 바꿀 수 있다. `direct` 가 있을 때만 300개 전체를 다시 채점 |
| `build_pdf(report, output, font_path)` | 보고서, PDF 경로, 한글 글꼴 | PDF 파일 | reportlab 사용 |
| `main()` | 명령행 | 파일 6개 | 아래 CLI |

CLI: `--all-results`, `--selected-dir`, `--reference`, `--out` 필수. 선택: `--font`(기본 `/System/Library/Fonts/Supplemental/AppleGothic.ttf`, macOS 경로), `--episode-reviews`, `--direct-evidence`.
출력: `review_report.json`, `300주소_재검토요약.csv`, `자금흐름_조사.json`, `자금흐름_거래근거.csv`, `담당자_검사표.json`, `선정한10건_재검토_검사표.pdf`.

### 2.6 `data-pipeline/direct_evidence.py` (버전 `direct-evidence-v2`)

거래 1건의 영수증 로그로 필수 근거 7개를 판정한다. trace 를 쓰지 않으므로(무료 플랜에서 막힘) 내부 호출은 로그로만 추정하고, 네이티브 ETH 는 블록 단위 잔고로 대사한다.
v2 는 이름 붙인 규칙 11개(`RULES`, 결과 파일의 `rules` 키)를 더했다. 규칙별 내용과 확인 사례는 `data-pipeline/reports/DIRECT_EVIDENCE.md` 7절.

원문 접근과 해석:

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `env_key(name)` | 이름 | 문자열 또는 없음 | 환경 변수, `RADIUS_ENV_FILE` 이 가리키는 파일, 저장소 루트 `.env` 순으로 찾는다 |
| `Source(out, key=None, offline=False, transport=None)` | 캐시 폴더, 키, 오프라인 여부, 시험용 전송 함수 | 객체 | 응답을 바이트 그대로 `responses/` 에 SHA-256 과 함께 저장. 허용 메서드 목록 밖이거나 `latest` 같은 움직이는 블록 태그면 거부. 오프라인에서 캐시가 없으면 오류 |
| `Source.call(self, method, params)` | 메서드, 인자 | 결과 | 캐시 우선, 없으면 요청(간격 0.15초, 최대 6회, 대기 2·(시도+1)초) |
| `Source.ref(self, method, params)` | 같음 | `{method, response}` | 근거에 붙일 원문 파일 위치 |
| `classify_logs(logs)` | 영수증 로그 | 분류 dict | `swaps`, `transfers`, `wraps`, `flash`, `liquidation`, `liquidity`, `lending`, `non_erc20_transfer`, `unidentified`, `vault_swap_logs`(Balancer V3) 등으로 나눔 |
| `decode_any_swap(log, tokens)` | Swap 로그, 풀 토큰 | 스왑 다리 dict | Uniswap V2, Aerodrome V2, V3 호환, Pancake V3, Uniswap V4 |
| `decode_vault_swap(log)` | Balancer V3 Vault Swap 로그 | 스왑 다리 dict | 시장 = 풀(topic 1), 정산 = Vault. 규칙 `balancer_v3_swap` |
| `asset(token)`, `cycle_view(swaps)` | 토큰, 스왑 다리 | 자산 주소, 순환용 다리 | 네이티브 ETH(0x0)를 WETH 로 합치고 둘 사이 랩은 순환에서 뺀다. 규칙 `eth_weth_one_asset` |
| `generic_legs(logs, classified, accounts, excluded)` | | 후보 다리 목록 | 해석 못 한 시장 중 이 거래에서 한 토큰을 받고 다른 한 토큰을 낸, 자기 로그가 있는 컨트랙트. 규칙 `generic_market` (공개 시장 확인은 `Verifier.public_market`) |
| `code_contains(code, address)`, `delegation_target(code)` | 바이트코드, 주소 | 참/거짓, 위임 대상 | 바이트 경계에 맞춘 20바이트 검색, EIP-7702 위임(`0xef0100…`) 대상. 규칙 `recipient_hardcoded_or_owner` |
| `find_cycles(swaps, max_legs=MAX_CYCLE_LEGS)` | 스왑 다리 목록 | 닫힌 순환 목록 | 같은 토큰에서 출발해 같은 토큰으로 돌아오는 스왑 경로. 최대 6다리 |
| `net_deltas(transfers, accounts)` | Transfer 목록, 주체 주소 집합 | 토큰별 순변화 | |
| `wrap_adjusted(deltas, wraps, accounts)` | 순변화, WETH 감싸기·풀기 | 보정된 순변화 | |
| `helpers(classified, swaps, subject, protocol, exclude=(), dropped=None)` | 분류, 스왑, 주체, 프로토콜, 뺄 주소 | 보조 실행 주소 | 거래 안에서 자금을 받아 넘기기만 하는 주소(pass_through) 또는 주체와 직접 연결된 주소(direct_link). 공개 라우터(`PUBLIC_ROUTERS`)와 `exclude` 는 빼고 `dropped` 에 이유를 적는다 |
| `subject_of(receipt)` | 영수증 | 주소 집합 | EOA + 호출 컨트랙트. 호출 대상이 공개 라우터면 EOA 만 |
| `group_helpers(receipt, classified, exclude=(), dropped=None)`, `transaction_group(receipt, classified, exclude=())` | 영수증, 분류 | 주소 집합 | 주체 묶음(EOA + 호출 컨트랙트 + 보조 실행 주소). V4 PoolManager·Balancer V3 Vault 는 보조 주소가 될 수 없다 |
| `shared_helpers(helper_users)`, `mark_shared_helpers(verifier, hashes)` | {보조 주소: [(EOA, 호출 대상)]}, 실행 묶음 | 공유 보조 주소 집합 | 같은 EOA 이거나 공개 라우터가 아닌 같은 호출 대상을 쓰면 관련 송신자. 무관한 묶음 둘 이상이 쓴 보조 주소는 어느 주체에도 넣지 않는다. 규칙 `shared_helper_not_subject` |
| `flash_terms(flash)`, `lender_status(classified, accounts)`, `flash_repaid(classified, accounts)` | 플래시론 이벤트 등 | 조건, 상환 여부 | 명시 수수료까지 정확히 갚았으면 자금 조달로 본다 |
| `market_boundaries(classified, swaps, v4_tokens_ok=True, redemptions=())` | | (풀별 일치, 정산 컨트랙트별 일치) | 풀: 받은·낸 양이 스왑 양과 정확히 같음. 정산 컨트랙트(V4 PoolManager, Balancer V3 Vault): 토큰별 Transfer 순액이 정산한 스왑의 순액과 같음(스왑이 없으면 0). 네이티브 ETH 다리는 빼고 잔고 대사로 확인. 규칙 `v4_settlement_exact` |
| `v4_native_settlement(swaps)` | 스왑 다리 | wei | V4 PoolManager 가 내준(+)·받은(-) 네이티브 ETH |
| `explain_transfers(classified, swaps, accounts, v4_tokens_ok, redemptions=())` | | (설명 여부, 설명 안 된 전송) | 주체의 모든 Transfer 가 해석된 시장·플래시론 상환·회수 다리로 설명되는지(`market_boundaries` 사용). 설명 안 된 이유: `pool_boundary_mismatch`, `v4_settlement_mismatch`, `flash_repayment_mismatch`, `mint_or_burn`, `counterparty_not_a_decoded_market` |
| `delivered_outside(classified, swaps, accounts)` | | 전송 목록 | 시장 출력이 주체도 시장도 아닌 주소로 간 것. 있으면 실패한 같은 자산·순수익 근거로 `not_arbitrage` 를 내지 않는다(규칙 `unlinked_value_blocks_negative`) |
| `side_events(classified, accounts, exact_markets)` | | (인정, 거부) | 자금 흐름이 met 일 때 대안이 아닌 미식별 이벤트: 주체, 흐름이 정확히 맞은 시장, 어떤 Transfer 에도 끼지 않은 컨트랙트가 낸 것. ERC-6909·1155 이동 이벤트는 거부. 규칙 `side_events_not_alternatives` |
| `redemption_legs(logs, classified, accounts, tokens_of)` | | 회수 다리 목록 | V2 LP 소각(`v2_burn`), 지분 소각 + V3 `Burn`·`Collect`(`share_burn_v3_collect`) |
| `marginal_rate(leg, state)` | 다리, 직전 풀 상태 | 수수료 반영 한계 교환비 | |
| `v2_fee(leg, reserves, token0)` | | 수수료 비율 또는 없음 | 실제 교환량에서 역산. 10% 이상이면 없음 |
| `gap_share(cycle, rates)` | 순환, 다리별 교환비 | `price_gap_share` 등 | 2다리는 `criteria_v2.decompose` 로 계산. 3다리 이상은 한 거래 안이라 시간 성분이 0이므로, 교환비 곱이 1보다 크면 1, 아니면 0 |
| `gate(status, detail, evidence=())` | 상태, 설명, 근거 | 근거 dict | 상태는 `met`, `not_met`, `pending`, `alternative_observed` |
| `decide(gates, liquidation, transfers_explained=False, native_settled=True, value_left_unlinked=False)` | 근거 7개, 청산 여부, 전송 설명 여부, 네이티브 대사 여부, 연결 안 된 곳으로 나간 가치 여부 | 상태 문자열 | 아래 규칙 |

`Verifier(src, to_block=DEFAULT_TO_BLOCK)`:

| 메서드 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `pool_tokens(self, pool)`, `v4_key(self, pool_id)`, `is_stable(self, pool)` | 풀 | 토큰 쌍 등 | `eth_call` 로 읽고 캐시 |
| `decode_swaps(self, classified)`, `decode_vault_swaps(self, classified)` | 분류 | (스왑, 해석 오류) | V4 다리에는 풀 키의 `v4_hooks` 를 붙인다 |
| `public_market(self, market, block, tx_hash, eoa, contract)` | 시장, 블록, 거래, 송신자, 호출 대상 | `{ok, reason, used_by, sources}` | 코드가 있고, 블록 -5~+4, -15~-6, +5~+14 창(eth_getLogs 10블록 제한)에서 송신자·호출 대상이 모두 다른 거래가 그 시장 로그를 냈는지. 창마다 다른 거래 3건까지 확인 |
| `generic_markets(self, record, receipt, classified, decoded, accounts)` | | 인정한 일반 시장 다리 | 닫힌 순환에 드는 후보만 `public_market` 으로 확인. 확인 기록은 `generic_markets` |
| `code_at(self, account, block)`, `owner_of(self, account, block)`, `linked_recipients(self, receipt, classified, accounts, candidates, block)` | | 코드, owner, {수령 주소: 근거} | 이익만 받은 밖 주소가 호출 컨트랙트 코드에 박혀 있거나 그 `owner()` 이면 토큰 계정에 넣는다 |
| `pre_trade_state(self, leg, block, tx_index)` | 다리, 블록, 거래 순번 | 직전 풀 상태 또는 `reason` | 같은 블록의 앞선 거래가 남긴 마지막 풀 로그, 없으면 직전 블록 상태. 훅 V4 풀은 그 풀의 slot0 과 Swap 이벤트 fee 를 쓰고, 호출 쪽에서 체결이 그 가격(수수료 뺌)보다 좋지 않은지 확인한다(`v4_hook_price_check`). 일반 시장·Balancer V3 는 `execution_rate=True` 를 돌려 체결 비율로 값을 매긴다(`execution_rate_for_opaque_markets`) |
| `gas_in(self, token, fee_wei, block)` | 시작 토큰, 가스비, 블록 | (환산 가스비, 근거) | WETH 는 1:1. USDC 는 Uniswap V3 WETH/USDC 0.05% 풀(`0xd0b5…f224`) 직전 블록 slot0 으로 환산. 풀 주소는 팩토리 `getPool` 로 확인. 그 밖의 토큰은 환산하지 않음 |
| `native_reconciliation(self, tx_hash, block, accounts, extra_native=0, attribute_shortfall=False)` | 거래, 블록, 주체 묶음, V4 네이티브 정산, 부족분 귀속 여부 | `met` 또는 `pending` | 블록 전후 잔고 차이 = 같은 블록의 주체 묶음 거래들의 (WETH 풀기 - 감싸기) - 가스비 - 밖으로 보낸 ETH + 받은 ETH + `extra_native`. 정수로 정확히 같아야 `met`. 묶음은 최대 4회까지 넓힌다. `attribute_shortfall` 이면 잔고가 적게 남은 경우에 한해, 모은 다른 그룹 거래가 모두 실패했고 블록 전체에서 그룹 주소가 보내거나 받은 다른 성공 거래가 없을 때 부족분을 `shortfall_wei`(지급)로 적고 `met` (`native_outflow_as_cost`). v2 필드: `v4_native_wei`, `value_net_wei`, `shortfall_wei`, `rule`, `other_block_transactions` |
| `assess(self, tx_hash, timestamp=None)` | 거래 해시 | 에피소드 dict | 거래 1건 판정의 시작점 |
| `lp_redemption(self, record, receipt, classified, swaps, errors, accounts, deltas, block, fee_wei)` | | `met`/`not_met` | 아래 상태 정의의 6개 조건 |
| `judge_cycle(self, record, gates, cycles, swaps, errors, classified, accounts, deltas, receipt, block, tx_index, fee_wei, where)` | | 맥락 dict (`cash_met`, `native_settled`, `token_accounts`, `value_left_unlinked`, `exact_markets`) | 닫힌 순환이 있을 때 나머지 근거를 판정. 순수익은 ETH·WETH 를 합친 `net_asset_deltas` 로 잰다 |

대상 선정과 출력:

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `top_peer(raw)` | 주소 선별 원문 | (최다 상대, 비중) | |
| `plan_targets(src, addresses, raw_dir, group, to_block, repeat_share=0.8, eoa_only=False)` | | 대상 목록 | 최다 상대가 코드가 있는 컨트랙트이고 송신의 80% 이상이면 그 컨트랙트 틀, 아니면 EOA 틀. `eoa_only` 면 항상 EOA 틀 |
| `transfer_list(src, direction, address, to_block, wanted, categories=("external",))` | | (행, 페이지 정보) | 최대 10페이지 |
| `run(src, targets, n, to_block, progress=print)` | 대상, 대상당 거래 수 | 결과 dict | 모든 대상의 표본을 먼저 모으고 `mark_shared_helpers` 다음에 대상마다 최근 n건 판정 |
| `run_tx_list(src, hashes, to_block, progress=print)` | 거래 해시 목록 | 예측 dict | 정답셋용. 판정 전에 `mark_shared_helpers` |
| `summarize(episodes, frames)` | | 요약 | 대상·EOA·전체별 상태 수 |
| `mask(address)`, `mask_hash(tx_hash)`, `masked_summary(result)` | | 문자열 | 주소 앞 6자·끝 4자, 해시 앞 10자·끝 4자 |

CLI: `--targets PATH` 또는 `--tx-list PATH` 중 하나 필수, `--out DIR` 필수. `--predictions-name`(기본 `predictions.json`, `--tx-list` 출력 파일 이름; v2 는 `predictions_v2.json`). `--plan ADDR_FILE --raw-dir DIR` 을 주면 `--targets` 경로에 대상 목록만 쓰고 끝난다(`--group`, `--eoa-only` 는 이때만 쓴다). `--cache`(기본 `<out>/../cache`), `--n`(기본 200, 1~200만 허용), `--to-block`(기본 `0x32B7F9A` = 53,182,362), `--offline`.

상태 결정 규칙:

```python
if liquidation:
    return "liquidation"
states = {k: gates[k]["status"] for k in GATE_ORDER}
if all(s == "met" for s in states.values()):
    return "arbitrage_validated"
if states["successful_execution"] == "not_met":
    return "not_arbitrage"
if "not_met" in states.values() and (states["complete_cash_flow"] in ("met", "not_met") or transfers_explained):
    failed = {k for k, v in states.items() if v == "not_met"}
    if value_left_unlinked and failed <= {"same_asset_quantity", "net_profit"}:
        return "hold"
    if not native_settled and "same_asset_quantity" in failed and failed <= {"same_asset_quantity", "net_profit"}:
        return "hold"
    return "not_arbitrage"
return "hold"
```

`decide` 다음에 상태가 `hold` 이고 유동성 이벤트가 있으며 `lp_redemption` 검사가 `met` 이면 상태를 `lp_redemption` 으로 바꾼다.
대안 설명 근거가 `alternative_observed` 인 거래는 `not_met` 이 아니므로 다른 근거가 모두 맞아도 `hold` 로 남는다.

필수 근거 7개의 판정 조건 (닫힌 순환이 있을 때):

| 근거 | met | not_met | pending |
| --- | --- | --- | --- |
| `successful_execution` | `receipt.status=1` | 실패 거래 | - |
| `distinct_markets` | 대표 순환이 시장 2개 이상을 지남 | 1개 | 순환 없음이고 해석 못 한 로그가 있을 때 |
| `same_asset_quantity` | 순환이 시작 토큰에서 닫히고 주체에 다른 토큰이 남지 않음(ETH·WETH 는 한 자산) | 다른 토큰이 남음 | 해석 못 한 스왑, 주체와 로그로 연결되지 않은 실행, 네이티브 대사 안 된 채 ETH/WETH 가 남음 |
| `complete_cash_flow` | 주체의 Transfer 가 모두 설명되고 네이티브 대사 `met` | (순환 없음일 때만) | 설명 안 된 전송, ERC-6909·1155 이동 이벤트, 같은 자산 근거가 pending, 네이티브 대사 불일치 |
| `net_profit` | 시작 토큰 순증가 - 환산 가스비 > 0 | 0 이하 | 자금 흐름 미확인, 가스비 환산 불가 |
| `price_gap_source` | 직전 상태 기준 가격차 비중 ≥ 0.7 | 0.7 미만 | 순환·순수익 조건 미충족, 직전 가격을 읽지 못함, 훅 풀 체결이 직전 가격보다 좋음, 모든 다리가 체결 비율 |
| `alternatives` | 로그가 모두 전송·승인·스왑·sync·WETH 감싸기, 또는 상환이 맞은 플래시론. 자금 흐름이 met 이면 `side_events` 가 인정한 미식별 이벤트도 | - (`alternative_observed`: 청산, 상환이 안 맞은 플래시론, 유동성 추가·회수, 대출·보상 이벤트, NFT 등 비 ERC-20 전송) | 이름을 모르는 이벤트(곁가지로 인정되지 않은 것) |

닫힌 순환이 없으면 2~6번째 근거 5개를 모두 `not_met` 으로 두고, 스왑 해석 오류가 있거나 토큰이 움직였는데 미식별·유동성·대출 이벤트가 있으면 `pending` 으로 둔다. 실패 거래는 5개 모두 `not_met`.

### 2.7 `data-pipeline/collect_answer_set.py` (버전 `answer-set-v1`)

검증기와 무관하게 공개 블록에서 라벨링할 거래를 고르고 빈 라벨 시트를 만든다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `stratum(swaps)` | 해석된 스왑 목록 | `"S1"` 또는 `"S2"` | S1: 서로 다른 풀 2개 이상(V4 는 풀 ID)을 지나고 어떤 토큰이 한 스왑의 입력이자 다른 스왑의 출력. 나머지 S2 |
| `window_swaps(src, window)` | `Source`, 구간 | 거래별 스왑 | `eth_getLogs` 를 10블록씩, Swap 시그니처 5개로 |
| `collect(src, to_block=de.DEFAULT_TO_BLOCK)` | `Source` | (풀, 구간 통계) | 해석된 스왑 2개 이상인 거래가 풀. 구간 끝이 `to_block` 을 넘으면 오류 |
| `sample(pool, seed=SEED)` | 풀 | 표본, 층 통계 | S1 은 150건 초과면 무작위 150건, S2 는 100건 초과면 무작위 100건 |
| `label_sheet(rows, seed=SEED)` | 표본 | 시트 행 | 시드+1 로 순서를 섞어 층이 드러나지 않게 함. 라벨 칸은 비움 |
| `write_sheet(path, sheet)` | 경로, 행 | CSV | |
| `requests_by_method(cache)` | 캐시 폴더 | 메서드별 요청 수 | |
| `main()` | 명령행 | 파일 3개 | `--out DIR` 필수, `--offline`. 캐시는 `<out>/raw` |

### 2.7-1 `data-pipeline/evaluate_answer_set.py`

레포 밖 `radius-data/` 의 입력으로 검증기 예측과 예비 라벨을 대조해 `mockup-data/answer_set_eval.json` 을 만든다. 표준 라이브러리만 쓴다.
최종 라벨 = 재판정(`adjudicated.csv`)의 `true_label`, 없으면 독립 라벨러의 `label`. 아비트라지 아님 = `not_arbitrage`·`lp_redemption`·`liquidation`, `unclear` 는 지표에서 빼고 따로 센다.
검증기: `arbitrage_validated` 는 아비트라지, `hold` 는 기권, 나머지는 아님. 답이 있는 거래는 정답셋 예측(기본 `predictions_v2.json`)을 먼저 보고 없으면 300개 주소 결과(기본 `random300_v2/results.json`)에서 찾는다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `wilson(k, n, z=1.96)` | 성공, 전체 | `[하한, 상한]` 또는 `None` | Wilson 95% 구간 |
| `ratio(k, n)` | | `{k, n, value, ci}` | |
| `mask_tx(h)`, `mask_addr(a)` | | 문자열 | 해시 앞 10자…끝 4자, 주소 앞 6자…끝 4자 |
| `verifier_class(status)`, `label_class(label)` | | `positive`/`abstain`/`negative`, `positive`/`excluded`/`negative` | |
| `load_inputs(data, predictions=None, random300=None, version="v2")` | radius-data 경로, 예측·300개 주소 결과 파일(없으면 `VERSION_FILES[version]`) | (경로 표, 입력 값) | 키 파일, 라벨, 재판정, 예측, 300개 주소 결과, 후보 |
| `build_rows(inp)` | | 거래별 행 | id, 집합, 층, 검증기 상태, 최종 라벨, 재판정 행 |
| `confusion(rows)` | | 라벨 x 상태 건수 | |
| `precision_counts(rows)` | | (맞은 양성, 양성) | |
| `evaluate(inp)` | | 평가 dict | 4.6 의 최상위 지표 키 |
| `subset_metrics(rows)` | 거래별 행 | 지표 dict | `unclear` 를 뺀 행의 정밀도·재현율·보류 비율·거짓 검증·확정 놓침 |
| `version_block(inp)` | | `{all_labelled, not_adjudicated}` | 정답셋 (a) 라벨 있는 전체, (b) 재판정 58건 밖 |
| `blind_v2_block(data, current, baseline, name="blind_v2")` | radius-data, 현재·v1 300개 주소 결과 | (블록, 경로) | 2차 블라인드 키·라벨로 새 검증 거래의 라벨러 일치율. 입력이 없으면 `None` |
| `evaluate_all(data, predictions=None, random300=None, baseline=True)` | | 평가 dict | `evaluate` + `versions` + `blind_v2`(+`run1`) + `generated_from`(입력별 SHA-256) |
| `main()` | `--data`(기본 `../radius-data`), `--out`, `--predictions`, `--random300`, `--no-baseline`(v1 비교·블라인드 생략) | JSON 파일 | |

`data-pipeline/build_blind_v2.py`: 2차 블라인드 입력을 만든다. `choose(v1, v2, cap=150, seed=20261112)` 는 v2 에서 새로 검증된 거래와 검증되지 않은 거래(스왑·Vault 스왑·해석 실패 합 2개 이상)를 같은 수만큼 고정 시드로 뽑는다. 섞어서(시드 +1) `blind_list.txt`, `_key_DO_NOT_GIVE_LABELER.json`(`id`=라벨러의 위치 번호 `B###`, `tx_hash`, `source`)를 쓰고, `answer-set-labeler/` 를 `labeler/` 로 복사하되 1차 실행용 수동 판정(`manual.py`)만 비운다. CLI: `--v1`, `--v2`, `--out`, `--cache`(라벨러 캐시 복사). 라벨은 `cd <out>/labeler && python3 label.py`.

### 2.8 `data-pipeline/link_candidates.py` (정책 `time-quantity-dominance-v1`)

같은 주체·같은 자산의 반대 방향 체결을 짝지어 후보를 만들고, 시간과 수량이 모두 더 가까운 후보만 고른다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `select_candidates(fills, *, window=None, tolerance=None)` | 체결 목록(`id`, `side`, `quantity`(정확한 수, float 금지), 정수 `time`, `subject`, `asset`, `chain_id`, `tx_hash`, `market`, 선택 `execution_id`), 시간창, 수량 허용 오차 | `policy`, `candidates`, `selected_count`, `ambiguous_count`, `scope` | 같은 거래의 분할 체결은 합친다. 시장이 겹치는 매수·매도는 짝짓지 않는다. 간격 > 시간창 또는 수량 오차 > 허용 오차면 후보에서 뺀다 |

후보 c 는 같은 거래를 공유하는 모든 경쟁 후보를 간격과 수량 오차 둘 다에서 이길 때만(둘 다 같거나 작고, 둘 다 같지는 않음) 선택된다.
`selection_reason`: `only_candidate`(경쟁 없음), `closer_in_time_and_quantity`(모두 이김), `alternative_selected`(다른 후보가 선택됨), `ambiguous`(누구도 모두 이기지 못함: 동률이거나 한쪽만 이김).

### 2.9 `data-pipeline/apply_criteria.py`

사례 입력에 연결 후보 선택과 판정 기준 v2 를 적용해 사례 결과 JSON 과 비교 문서를 만든다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `read_json(path)`, `serial(value)` | | | Fraction 을 문자열로 직렬화 |
| `quantities(legs)` | 다리 목록 | 수량 | |
| `collect(cache)` | 로컬 증거 DB 폴더 | 사례 입력 dict | `--cache` 를 줄 때만 |
| `gas(tx)` | 거래 | 가스비 | |
| `apply(data, *, asset_link=None, competing_buy=None)` | 사례 입력, 자산 연결 근거, 경쟁 매수 | 결과 dict | 사례마다 `decompose` 와 `evaluate` |
| `render_markdown(result)` | 결과 | Markdown | |
| `main()` | `--cache`, `--input`(기본 `data-pipeline/criteria_case_inputs.json`), `--report`(기본 `data-pipeline/CRITERIA_CASE_RESULTS.md`), `--output`(기본 `data-pipeline/criteria_case_results.json`) | 파일 2개 | |

`candidate_link` 근거는 `apply_criteria.py:138-140` 에서 정한다. 사례의 거래 묶음과 정확히 같은 후보가 선택됐으면 True, 그 후보가 다른 후보에 밀렸으면(`alternative_selected`) False, 동률·상충이거나 그런 후보가 없으면 None.
현재 결과는 사례 7건 모두 `hold` 다. POKT 사례는 수치 조건이 모두 맞지만(`rule_status=met`) 근거 조건이 남아 있고, Atomic 4건은 수치 조건 일부가 `pending`, 비교 사례 2건은 `not_met` 이다.

### 2.10 `data-pipeline/criteria_v2.py` (버전 `arbitrage-criteria-v2`)

손익이 어디서 왔는지(가격차, 시간 경과, 실행)를 나누고, 수치 조건과 근거 조건으로 상태를 정한다. 정답 라벨을 만들지 않는다(`ground_truth_label=None`).

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `decompose(legs, price)` | 다리 목록(`tx_hash`, `market`, `side`, `quantity`, `value`(Fraction), `time`), `price(market, t, side)` 함수 | 성분 dict | 매수·매도 중 작은 쪽(매칭 수량)만 나눈다. `price_gap_pnl + time_pnl + execution_pnl = gross_pnl` 이 정확히 성립. 가스비는 따로 |
| `evaluate(metrics, *, gas_cost=None, evidence=None)` | `decompose` 결과, 가스비(같은 단위), 근거 dict | `status`, `rule_status`, `checks`, `pending`, `failed`, `matched_net_pnl` | 근거 값은 True/False/None 만 허용 |
| `evidence_keys()` | 없음 | 6개 이름 | `same_subject`, `same_asset`, `opposite_sides_distinct_markets`, `alternative_explanations_reviewed`, `cash_flows_reconciled`, `candidate_link` (`candidate_link` 는 입력에 있을 때만 검사) |

성분 정의: 시작 시각을 첫 다리 시각으로 두고, 다리마다 부호(매도 +, 매수 -) × 수량 × 가격으로

- 가격차 성분 = 시작 시각 가격으로 계산한 값의 합
- 시간 성분 = (체결 시각 가격 - 시작 시각 가격)으로 계산한 값의 합
- 실행 성분 = 실제 체결 금액 - 체결 시각 가격으로 계산한 값의 합
- 가격차 비중 = max(가격차 성분, 0) / (|가격차 성분| + |시간 성분|)

수치 조건 6개 = 판정 조건 4개 + 연결 범위 조건 2개:

| 검사 이름 | 구분 | 비교 |
| --- | --- | --- |
| `price_gap_share` | 판정 | 가격차 비중 ≥ 0.7 |
| `trade_interval` | 판정 | 첫 다리부터 마지막 다리까지 ≤ 300초 |
| `residual_position` | 판정 | \|순포지션 변화 비율\| ≤ 0.03 |
| `cost_coverage` | 판정 | 가격차 성분 > 가스비 - 실행 성분 |
| `link_window` | 연결 범위 | 간격 ≤ 300초 |
| `quantity_tolerance` | 연결 범위 | \|순포지션 변화 비율\| ≤ 0.1 |

순포지션 변화 비율 = (매수 합계 - 매도 합계) / max(매수 합계, 매도 합계). 값이 없으면(None) 그 검사는 `pending` 이다. 가스비가 없으면 0으로 보지 않고 `cost_coverage` 를 `pending` 으로 둔다.

```python
rule_status = ("not_met" if False in numeric else
               "pending" if None in numeric else "met")
evidence_complete = all(v["passed"] is True for k, v in checks.items() if k in evidence_keys())
status = ("hold" if not evidence_complete or rule_status == "pending" else
          "arbitrage_candidate" if rule_status == "met" else "criteria_not_met")
```

근거 조건이 하나라도 True 가 아니면(False 포함) 수치 조건이 미충족이어도 `hold` 다.

### 2.11 `data-pipeline/prices.py` (버전 `prices-v1`)

체인 간 사례의 각 거래 시각에 양쪽 체인 풀의 가격을 블록 단위로 읽는다. 공개 RPC(Ethereum `eth.drpc.org`, Base `mainnet.base.org`)를 쓴다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `load_markets(path=ROOT / "markets.json")` | 시장 정의 파일 | 시장 목록 | |
| `v4_swap_fees(protocol, lp)` | 프로토콜 수수료(방향별 12비트), LP 수수료 | (zeroForOne, oneForZero) 총 수수료 | pips 단위 |
| `human_price(market, raw)` | 시장, 원시 가격 | 소수점 반영 가격 | |
| `Prices(store, offline=False)` | 증거 DB | 객체 | |
| `Prices.timestamp(self, chain, number)` | 체인, 블록 | 시각 | |
| `Prices.block_before(self, chain, t)` | 체인, 시각 | 시각이 t 보다 이른 마지막 블록 | 가장 가까운 저장 블록에서 블록 간격(Ethereum 12초, Base 2초)으로 추정한 뒤 범위를 넓혀 이분 탐색 |
| `Prices.tokens_match(self, market, block)` | | bool | 풀 토큰이 정의와 같은지 |
| `Prices.observe(self, market, block)` | | 가격 관측 | V2 계열 수수료는 0.3% 상수(풀에서 읽지 않음) |
| `snapshot(prices, assets, markets, asset, times)` | | 시각별 가격 표 | |
| `main()` | `--out`(기본 `data-pipeline/output/base-pilot`), `--case`, `--asset`(기본 POKT), `--offline` | 파일 | |

### 2.12 사이트 내보내기

| 파일·함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `mockup-data/export_screen_review.py` `export(report, source_bytes, source_name, raw_root)` | `review_report.json` 내용·바이트·이름, 원문 폴더 | 화면용 dict | 주소별 점수 항목, 근거 거래 예시, 대표 10건 비교, 원본 SHA-256 |
| 같은 파일 `raw_moves(raw, h)`, `evidence(r, raw)`, `address_row(r, raw, raw_src)`, `find_raw(root, r)`, `sha_file(path)`, `main()` | | | 사용: `python3 mockup-data/export_screen_review.py <review_report.json> [출력 경로]` (기본 `mockup-data/screen_review.json`) |
| `mockup-data/verify_expected.py` `build(prev)`, `main()` | 이전 `verify_expected.json`, 저장소 산출물, 원문(있으면) | `verify_expected.json` | 파이프라인 함수를 부르지 않고 표준 라이브러리로 기대값을 다시 계산. 묶음 a 후보 선택, b 손익 계산, c 주소 점수, d 보류 처리, e 거래 추적. 원문이 없으면 이전 기대값을 재사용하고 표시 |
| 같은 파일 `find_radius()` | 없음 | 경로 또는 없음 | 상위 폴더를 거슬러 올라가며 `radius-data` 를 찾음 |
| `mockup-data/build_mockup.py` `rpc_nonce(a)`, `feat_rows(rows)`, `load_template(path)` | | | `python3 build_mockup.py <출력 HTML> [템플릿]`. `app/` 의 JS·CSS 와 `rules.js`, 판정 기준 결과·주소 검사·검증 JSON 을 한 HTML 에 넣음. `rpc_nonce` 는 공개 RPC 에 논스를 물어보며 실패하면 없음 |
| `deploy/build.sh [레포 경로]` | | `site/index.html`, `site/story.html` | 위 빌드를 두 번 실행 |
| `mockup-data/export_direct_evidence.py` `address_entry(rows, meta)` | 한 주소의 검증기 에피소드 목록, `token_meta` 결과 | `direct_evidence.json` 의 `addresses` 값 하나 | 상태 개수, 보류 사유 상위 6개, 검증·청산·LP 회수 거래 상세(블록·거래 순서로 정렬). `export()` 와 `live_screen.py` 가 같이 쓴다 |
| 같은 파일 `token_meta(root, tokens, paths=None)` | 토큰 주소 집합, 원문 경로 목록(없으면 `random300` 원문 전체) | 토큰 -> 기호·소수 자릿수 | 수집 원문의 전송 기록에서 토큰 기호를 찾음 |

### 2.13 `mockup-data/rules.js` (PoC 규칙 엔진)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `detectRules(rows)` | 행 목록(`t`, `out`, `ok`, `m`, `nm`, `wei`(BigInt), `tok`, `peer`, `k`) | 규칙 결과 R1~R6 과 `verdict` | 아래 규칙 |
| `isBridge(m, nm)` | 함수 이름, 컨트랙트 이름 | bool | 브리지 함수 이름 또는 브리지 컨트랙트 이름 패턴 |
| `isBuy(r)` | 행 | bool | 성공한 송신이고 ETH 로 토큰을 산 함수 이름, 또는 swap 이면서 토큰이 들어옴 |
| `isSell(r)` | 행 | bool | 성공한 송신이고 토큰을 ETH 로 판 함수 이름, 또는 swap 이면서 USDC·WETH 아닌 토큰이 나감 |

| 규칙 | 걸리는 조건 |
| --- | --- |
| R1 cycle | 0.05 ETH 이상 입금 후 30분 안에 매수와 브리지가 이어지는 묶음이 3회 이상 |
| R2 roundtrip | 매수·매도 30건 이상, 적은 방향 비중 ≥ 0.35, 방향 전환율 ≥ 0.5 |
| R3 fixed | 같은 금액 송신 5회 이상이고 그 비중 ≥ 0.4 |
| R4 relay | 받은 뒤 72시간 안에 다른 곳으로 0.001 ETH 이상 또는 토큰 1개 이상을 넘긴 쌍이 3개 이상, 보낸 곳 3곳 이하 |
| R5 lookalike | 다른 주소인데 0x 뒤 4자와 끝 3자가 같음 |
| R6 allday | 시간대 균등도 ≥ 0.9, 기간 ≥ 7일, 송신 ≥ 50건 |

`verdict` 는 위에서부터 처음 맞는 것: R1 이면 `아비트라지 후보 (대응 시장 미검증)`, R2 면 `왕복 스왑 봇`, R4 면 `거래소 중계 지갑`, R3 이고 금액이 1e13 wei 미만이면 `주소 위장 공격`, R6 이 아니고 송신 30건 이상이면 `사람 행동에 가까움`, 그 밖은 `판정 보류`.
`screen_addresses.py` 는 이 문구를 `SAFE_VERDICTS` 로 바꿔 적는다(예: `왕복 스왑 봇` -> `매수·매도 교대 패턴`). 송신 기록이 7일 미만이면 `사람 행동에 가까움` 대신 `판정 보류 (송신 기록 N일치)` 로 둔다.

### 2.14 `data-pipeline/live_screen.py` (실시간 판정)

300개에 없는 주소 하나를 지금 판정한다. 새 판정 규칙은 없고, 일괄 처리에서 쓰는 함수를 같은 순서로 부른다.

`screen_address(address, *, n=50, to_block=None, progress=None, cache_dir=None, transport=None, rpc_cache=None, verifier_to_block=None, eth_back_limit=0, offline=False)`

| 단계 (진행 문구) | 호출 | 비고 |
| --- | --- | --- |
| 기준 블록 확인 | `eth_getBlockByNumber("safe")` | `to_block` 을 주면 건너뛰고, 이때 `meta.to_block_time` 은 없음 |
| 주소 확인 (EOA 여부) | `eth_getCode(address, to_block)` | 코드가 있으면 `LiveError(kind="contract")`. `0xef0100…`(EIP-7702 위임)은 EOA 로 본다. 수집 원문 캐시가 있으면 원문의 `code` 로 판단 |
| 거래 목록 수집 중 (송신 N쪽 · 수신 M쪽, 1쪽 최대 1,000건) | `screen_addresses.fetch` | 300개와 같은 한도(1쪽 1,000건, 추가 5쪽). `eth_back_limit` 기본 0 은 review-v3 수집과 같음 |
| 점수 계산 | `screen_addresses.screen` | 기록이 없으면 `LiveError(kind="no_history")` |
| 검증기 거래 목록 수집, 검증기 실행 (k/n) | `direct_evidence.plan_targets(..., eoa_only=True)`, `direct_evidence.run(src, targets, n, to_block)` | 300개와 같은 EOA 틀, 최근 송신 거래 최대 `n` 건 |
| 결과 정리 | `screen_scoring.apply(result, None, direct=doc)`, `export_screen_review.address_row`, `export_direct_evidence.address_entry`·`token_meta` | `build_screen_report` 와 같은 재단계 |

반환 `{screen_row, direct, tokens, meta}`:

- `screen_row`: `screen_review.json` 의 `addresses[]` 한 줄과 같은 키.
- `direct`: `direct_evidence.json` 의 `addresses` 값 하나와 같은 모양.
- `tokens`: `direct` 에 나오는 토큰의 기호·소수 자릿수.
- `meta`: `kind`(`live_screen`), `address`, `to_block`, `to_block_hex`, `to_block_time`, `verifier_to_block`, `computed_at`(KST), `n_per_target`, `eth_back_limit`, `offline`, `versions`, `code_sha256`(판정 코드 파일 10개), `seconds{collect, score, verify, total}`, `requests{total, http, retried, by_method, verifier_cache_misses}`, `cache{screen_raw}`, `sample`.

같은 종료 블록·같은 원문으로 300개 중 한 주소를 다시 판정하면 저장된 행과 같다(`test_live_screen.py`). 정의상 다른 값은 두 개다: `raw_source.file`(캐시 경로)과 `direct_evidence.sha256`(검증기 결과 문서 전체의 해시: 300개 문서와 한 주소 문서). 300개는 수집 블록과 검증기 블록이 달라서 재현할 때만 `verifier_to_block` 을 따로 준다.

| 함수·클래스 | 설명 |
| --- | --- |
| `api_key()` | `ALCHEMY_API_KEY` 환경 변수, `RADIUS_ENV_FILE` 이 가리키는 파일, 저장소 루트 `.env` 순서. 없으면 `LiveError(kind="config")`. 키는 출력·로그·오류 문구에 넣지 않음 |
| `Transport(key, min_interval=0.12, timeout=30, retries=5, backoff=1.5)` | Alchemy Base Mainnet JSON-RPC. 429(HTTP 또는 JSON 오류 코드)·5xx·시간 초과는 `backoff·2^k` 초 기다려 재시도. 끝까지 실패하면 `rate_limit`·`network` 오류. 401·403 은 재시도 없이 `config`(무료 플랜에서 막힌 메서드면 검증기처럼 오류 응답을 돌려줌). 메서드별 요청 수 `counts` |
| `LiveSource(out, transport, offline, on_call)` | `direct_evidence.Source` 를 그대로 쓰되 네트워크만 `Transport` 로 보냄. 응답 캐시는 내용 주소 방식이라 주소 사이에서 공유됨 |
| `safe_block`, `code_kind`, `account_kind`, `code_sha256` | 기준 블록, 코드 종류(`eoa`·`eip7702`·`contract`), 판정 코드 해시 |
| `LiveError(message, kind)` | `kind`: `input`, `config`, `rate_limit`, `network`, `rpc`, `contract`, `no_history`. `message` 는 화면에 그대로 보여 줄 한국어 |

캐시 (`cache_dir`, 기본 `site-server/state/live/`):

- `screen/<to_block_hex>/<주소>.json`: 수집 원문. 있으면 다시 받지 않음.
- `rpc/responses/…`: 검증기 응답 캐시.
- `direct/<to_block_hex>/<주소>.json`: 검증기 결과 문서 전체.

CLI: `python3 data-pipeline/live_screen.py <주소> [--n 50] [--to-block N] [--cache 경로] [--json 출력]`. 진행 문구는 표준 오류로, 단계·검증기 상태 수·요청 수 요약은 표준 출력으로 낸다.

### 2.15 `site-server/server.py` 실시간 판정 API

| 요청 | 응답 |
| --- | --- |
| `POST /api/screen {"address": "0x…"}` | 입력 검증(40자리 16진수, 400) → 같은 주소·같은 UTC 날 결과가 있으면 `200 {status: done, result, cached: true}` → 진행 중이면 `202 {job}` → 하루 한도면 `429 {quota: true, error}` → `eth_getCode` 로 EOA 확인(컨트랙트면 `400 {contract: true, error}`, 확인 실패면 503) → 횟수 1회 사용 → 대기열에 넣고 `202 {job}` |
| `GET /api/screen/<주소>` | `{status: done, result, cached}` 또는 `{status: running, job}` 또는 `{status: none}`. 모두 `quota{used, limit}` 포함 |
| `GET /api/job/<id>` | 기존 작업 조회. 판정 작업은 `step` 에 진행 문구, 대기 중이면 "대기 중 (앞에 N건)". 끝나면 `result`(`screen_address` 반환값), 실패하면 `error`·`error_kind` |
| `GET /api/quota` | 기존 값에 `screen{used, limit}` 추가. `running` 은 대기 중인 판정도 센다(자동 배포가 판정 중에는 건너뜀) |

- 작업은 스레드 하나가 대기열에서 하나씩 실행한다.
- 실패하거나 시간을 넘기면 횟수를 돌려준다.
- 시간 한도는 진행 문구가 바뀔 때 확인한다. 이미 보낸 요청 하나는 끝까지 기다린다(요청당 최대 30초).
- 결과 캐시는 `state/screen/<주소>/<기준 블록의 UTC 날짜>.json`, 하루 사용량은 `state/screen_usage.json`(UTC 날이 바뀌면 0)이다.

## 3. 파라미터 표

근거 칸에 출처 문서가 있으면 적었다. 출처가 없으면 "탐색값, 근거 없음" 이다. 표의 어떤 값도 라벨로 보정되지 않았다.

### 3.1 주소 선별

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| Alchemy 요청 간격 | 0.4 | 초 | `data-pipeline/screen_addresses.py:63` | 무료 플랜 속도 제한(429)을 피하려는 값. 탐색값, 근거 없음 |
| 요청 재시도 | 6회, 대기 3·(시도+1) | 회, 초 | `screen_addresses.py:60,78` | 탐색값, 근거 없음 |
| 전송 목록 페이지 크기 | 1,000 (`0x3e8`) | 건 | `screen_addresses.py:88` | Alchemy `maxCount` 최댓값 |
| 추가 페이지 상한 | 5 | 페이지 | `screen_addresses.py:143` | 요청량 제한. 탐색값, 근거 없음 |
| 매도 후보 잔고 확인 상한 | 200 (CLI 기본) | 건/주소 | `screen_addresses.py:128,437` | 요청량 제한. 선정 10건은 10000 으로 다시 돌림 (SCREEN_REVIEW_v4.md) |
| 고빈도 | 하루 송신 ≥ 100 | 건/일 (UTC) | `screen_addresses.py:289`, 사본 `screen_checks.py:3` | 탐색값, 근거 없음 |
| 한 상대 반복 | 송신 ≥ 20, 비중 ≥ 0.8 | 건, 비율 | `screen_addresses.py:291`, 사본 `screen_checks.py:3` | 탐색값, 근거 없음 |
| 사람 판정 최소 기간 | 7 | 일 | `screen_addresses.py:352` | 사이트 실시간 분석과 같게 맞춤 (주석) |
| 매매 교대 조건 | 30, 0.35, 0.5 | 건, 비율, 비율 | `screen_checks.py:5`, `mockup-data/rules.js:38` | 탐색값, 근거 없음 |
| 전환율 경계 표시 | ±0.01 | 비율 | `screen_checks.py:17` | 재검토 우선순위 표시용 (SCREEN_REVIEW_v4.md). 임계값 조정이 아님 |
| 24시간 활동 | 균등도 0.9, 7일, 50건 | 비율, 일, 건 | `rules.js:67`, 사본 `screen_checks.py:4` | 탐색값, 근거 없음 |
| 점수 가중치 | activity 1, concentration 1, alternating_trades 1 | 점 | `screen_scoring.py:17` | 초기값. 라벨이 없어 보정 안 함 (SCREEN_SCORING_v5.md) |
| 점수 기준점 | 2 | 점 | `screen_scoring.py:17` | 초기값. 보정 안 함 |
| 활동 반점 | 0.5 (100건 이상인 날 1일) | 점 | `screen_scoring.py:78` | 서로 상관된 신호를 한 묶음 상한 1점으로 묶기 위한 값. 탐색값, 근거 없음 |
| 아비트라지 정황 강함 | 독립 에피소드 ≥ 2 | 건 | `screen_scoring.py:93` | 한 거래의 반복 복사를 막기 위한 최소값. 탐색값, 근거 없음 |
| EntryPoint 주소 | v0.6, v0.7, v0.8 공식 주소 | 주소 | `screen_scoring.py:9-13` | ERC-4337 공식 배포 주소. 접두사 추측 금지 |

### 3.2 PoC 규칙 엔진 (`mockup-data/rules.js`)

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| R1 최소 입금 | 0.05 | ETH | `rules.js:19` | 탐색값, 근거 없음 |
| R1 묶음 시간 | 30 | 분 | `rules.js:21` | 탐색값, 근거 없음 |
| R1 최소 횟수 | 3 | 회 | `rules.js:29` | 탐색값, 근거 없음 |
| R2 | 30, 0.35, 0.5 | 건, 비율, 비율 | `rules.js:38` | 탐색값, 근거 없음 |
| R3 | 5회, 0.4 | 회, 비율 | `rules.js:45` | 탐색값, 근거 없음 |
| R3 위장 금액 상한 | 1e13 | wei | `rules.js:74` | 소액(0.00001 ETH 미만) 반복 송신. 탐색값, 근거 없음 |
| R4 | 72시간, 0.001 ETH 또는 토큰 1개, 쌍 3개, 상대 3곳 | 시간, ETH, 개 | `rules.js:51,54` | 탐색값, 근거 없음 |
| R5 | 앞 4자, 끝 3자 | 글자 | `rules.js:9` | 주소 위장 공격이 앞뒤 글자를 맞추는 방식. 글자 수는 탐색값, 근거 없음 |
| R6 | 0.9, 7일, 50건 | 비율, 일, 건 | `rules.js:67` | 탐색값, 근거 없음 |
| 사람 판정 최소 송신 | 30 | 건 | `rules.js:75` | 탐색값, 근거 없음 |

### 3.3 직접 근거 검증기와 정답셋

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| 고정 종료 블록 | 53,182,362 (`0x32B7F9A`) | 블록 | `data-pipeline/direct_evidence.py:45` | `known_arb5` 원문의 가장 최근 거래 블록 (2026-10-28 02:21 UTC) |
| 요청 간격 | 0.15 | 초 | `direct_evidence.py:217` | 무료 플랜 속도 제한. 탐색값, 근거 없음 |
| 재시도 | 6회, 대기 2·(시도+1) | 회, 초 | `direct_evidence.py:216,230` | 탐색값, 근거 없음 |
| 순환 최대 다리 | 6 | 다리 | `direct_evidence.py:144` | 탐색 범위 제한. 탐색값, 근거 없음 |
| V2 수수료 상한 | 10% 미만 | 비율 | `direct_evidence.py:783` | 역산 수수료가 이보다 크면 V2 형식이 아니라고 봄. 탐색값, 근거 없음 |
| 네이티브 대사 묶음 확장 | 4 | 회 | `direct_evidence.py:1110` | 탐색값, 근거 없음 |
| 가스비 환산 풀 | Uniswap V3 WETH/USDC, 수수료 500 (0.05%) | 풀 | `direct_evidence.py:56,1078` | 팩토리 `getPool` 로 주소를 확인 |
| 가격차 비중 기준 | 0.7 | 비율 | `direct_evidence.py:1558` -> `criteria_v2.py:7` | 판정 기준 v2 와 같은 값 |
| 컨트랙트 틀 기준 | 0.8 | 비율 | `direct_evidence.py:1585` | 주소 선별의 한 상대 반복과 같은 값 |
| 전송 목록 페이지 상한 | 10 | 페이지 | `direct_evidence.py:1625` | 요청량 제한. 탐색값, 근거 없음 |
| 대상당 거래 수 | 기본 200, 범위 1~200 | 건 | `direct_evidence.py:1789,1793` | 기업 담당자가 알려 준 EOA 5개는 200, 대조군·무작위 300은 50으로 실행 (DIRECT_EVIDENCE.md, ANSWER_SET.md) |
| 일반 시장 공개 확인 창 | 블록 −5~+4, −15~−6, +5~+14 (10블록 창 3개), 창마다 다른 거래 3건까지 | 블록, 건 | `direct_evidence.py:929-949` | `eth_getLogs` 10블록 한도. 범위·건수는 탐색값, 근거 없음 |
| 공개 라우터 목록 | 10개 (SwapRouter02, Universal Router 2종, Aerodrome Router, 1inch v6, 0x AllowanceHolder, ParaSwap v6.2, LI.FI, Odos v2, KyberSwap) | 주소 | `direct_evidence.py:83` | 손으로 적은 목록(재판정에서 SwapRouter02 와 공유 실행 컨트랙트를 보조 주소로 잘못 넣은 것이 계기). 빠진 라우터가 있을 수 있다 |
| Balancer V3 Vault | `0xba13…9ba9` | 주소 | `direct_evidence.py:73` | 모든 체인에서 같은 주소(코드 주석) |
| 2차 블라인드 표본 | 새 검증 150 + 검증 안 된 거래(스왑 2개 이상) 150, 시드 20261112 | 건 | `data-pipeline/build_blind_v2.py:24` | 라벨 작업량. 탐색값, 근거 없음 |
| 정답셋 구간 | W1 53,182,343-53,182,362, W2 53,031,143-53,031,162, W3 52,890,743-52,890,762 | 블록 | `data-pipeline/collect_answer_set.py:41-45` | W1 20블록에서 닫힌 순환 약 29건을 보고, 3구간이면 60~150건이 될 것으로 정함 (주석, ANSWER_SET.md 2절) |
| 표본 시드 | 20261112 | | `collect_answer_set.py:46` | 작성 날짜 |
| 표본 상한 | S1 150, S2 100 | 건 | `collect_answer_set.py:47` | 라벨 작업량. 탐색값, 근거 없음 |
| 로그 조회 단위 | 10 | 블록 | `collect_answer_set.py:48` | 무료 플랜 `eth_getLogs` 범위 한도 |

### 3.4 판정 기준 v2 와 가격

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| 가격차 비중 최소 | 7/10 | 비율 | `data-pipeline/criteria_v2.py:7` | "수익의 대부분이 시작 시점 가격 차이에서 나와야 한다" (CRITERIA_v2.md). 70% 라는 값 자체는 탐색값, 근거 없음 |
| 대응 매수·매도 간격 최대 | 300 | 초 | `criteria_v2.py:8` | POKT 사례 16초를 보고 정함. 사례 1건뿐 (CRITERIA_v2.md) |
| 순포지션 변화 최대 | 3/100 | 비율 | `criteria_v2.py:9` | 끝나면 포지션이 원래대로 돌아와야 함. 3% 는 탐색값 (CRITERIA_v2.md) |
| 연결 시간창 | 300 | 초 | `criteria_v2.py:10` | 후보 탐색값 (CRITERIA_v2.md) |
| 수량 허용 오차 | 1/10 | 비율 | `criteria_v2.py:11` | 후보 탐색값 (CRITERIA_v2.md) |
| 블록 간격 | Ethereum 12, Base 2 | 초 | `data-pipeline/prices.py:16` | 체인 블록 생성 간격 |
| V2 계열 수수료 | 3000 | pips (0.3%) | `prices.py:19` | Uniswap V2 계열 상수. 풀에서 읽지 않음 |

### 3.5 실시간 판정

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| 검증기 대상당 거래 수 `n` | 50 | 건 | `live_screen.py` `screen_address` | 300개와 같음 (`direct_evidence.json` `n_per_target`) |
| 매도 후보 ETH 수령 확인 `eth_back_limit` | 0 | 건 | 같은 곳 | review-v3 수집과 같음 |
| 기준 블록 | `safe` | 블록 태그 | 같은 곳 | 재구성되지 않을 블록. 검증기 캐시는 움직이는 태그를 거부한다 |
| 요청 최소 간격 | 0.12 | 초 | `Transport` | 탐색값, 근거 없음 |
| 요청 시간 초과 | 30 (EOA 확인은 15) | 초 | `Transport`, `server.py` `screen_account_kind` | 탐색값, 근거 없음 |
| 재시도 | 5 (EOA 확인은 2), 대기 1.5·2^k | 회, 초 | `Transport` | 탐색값, 근거 없음 |
| 하루 새 주소 한도 `SCREEN_LIMIT` | 200 | 회/UTC 일 | `server.py` (환경 변수) | 운영 비용 상한. 탐색값 |
| 판정 시간 한도 `SCREEN_TIMEOUT` | 600 | 초 | `server.py` (환경 변수) | 측정 최대 약 110초의 5배 정도 |
| 화면 진행 조회 간격, 최대 대기 | 2.5, 15 | 초, 분 | `mockup-data/app/js/67-screen.js` | 탐색값 |

## 4. 데이터 형식

### 4.1 직접 근거 검증기 `results.json` (`<out>/results.json`)

최상위 키: `verifier`(`direct-evidence-v2`; v1 결과도 같은 형식), `generated_at`, `to_block`, `n_per_target`, `targets_sha256`, `cache`, `code_sha256`, `new_requests`, `summary`, `rules`(v2: 규칙 이름 -> 한 줄 설명), `shared_helpers`(v2: 공유 보조 주소 -> 쓴 (EOA, 호출 대상) 목록), `frames`, `episodes`, `scope`.
`--tx-list` 실행의 `predictions.json` 은 `n_per_target`·`targets_sha256`·`frames` 대신 `tx_list_sha256` 을 갖는다.

`summary`: `by_target`, `by_eoa`, `total`. `total` 은 `transactions`, 상태 5개별 건수, `reasons`, `gate_status`, `flash_loan_is_only_open_gate`, `flash_loan_funding`, `closed_cycles`, `examples` 를 갖는다.

`frames[]`: `address`, `frame`(`contract`/`eoa`), `group`, `label`, `callers`, `eoas`, `code_bytes`, `collected_calls`, `list_pages`, `sample`, `window`.

`episodes[]` (거래 1건):

| 키 | 형식 | 뜻 |
| --- | --- | --- |
| `tx_hash`, `block_number`, `tx_index`, `timestamp` | 문자열, 정수 | 거래 위치 |
| `eoa`, `contract` | 주소 | 보낸 EOA, 호출 대상 |
| `subject` | `{eoa, contract, helpers, helper_basis}` + v2 `excluded_helpers`(뺀 주소 -> `public_router`/`shared_by_unrelated_senders`), `profit_recipients`(주소 -> `hardcoded_in_called_code`/`owner`), `profit_recipient_evidence` | 주체 묶음과 보조 실행 주소를 넣은 근거 |
| `frame`, `frame_address`, `target_group`, `target_label` | 문자열 | 어느 대상에서 뽑혔는지 |
| `receipt` | `{method, response}` | 영수증 원문 위치 |
| `gas` | `{fee_wei, l1_fee_wei, payer, in_start_token, conversion}` | 가스비와 시작 토큰 환산 |
| `events` | `{flash, liquidation, liquidity, lending_or_reward, unidentified, non_erc20_transfer}` | 분류된 이벤트 |
| `swaps`, `swap_decode_errors` | 목록 | 해석된 스왑 다리(V4 는 `v4_hooks`), 해석 실패 |
| `vault_swaps` | 목록 | v2: Balancer V3 Vault Swap 다리 |
| `generic_markets` | 목록 | v2: 일반 시장 후보와 `public_market` 확인 결과(`ok`, `reason`, `used_by`, `sources`) |
| `cycles`, `primary_cycle` | 목록, dict | 닫힌 순환 전체와 판정에 쓴 대표 순환 |
| `net_token_deltas` | 토큰 -> 원시 수량 문자열 | 주체 묶음의 토큰 순변화 |
| `net_asset_deltas` | 토큰 -> 원시 수량 문자열 | v2: ETH·WETH 를 합친 순변화(WETH = 전송 순변화 + V4 네이티브 + value 순액 − 부족분). 같은 자산·순수익 근거는 이것을 쓴다 |
| `delivered_outside` | 목록 | v2: 시장 출력이 주체·시장 밖 주소로 간 전송 |
| `side_events` | `{accepted, rejected}` | v2: 대안이 아닌 미식별 이벤트와 거부 이유 |
| `unexplained_transfers` | 목록 | 설명되지 않은 전송과 이유 |
| `native_reconciliation` | `{status, reason, observed_delta_wei, expected_delta_wei, accounts, block_transactions, sources}` + v2 `v4_native_wei`, `value_net_wei`, `shortfall_wei`, `rule`, `other_block_transactions` | 블록 단위 ETH 대사 |
| `pre_trade_states`, `price_gap` | 목록, dict | 직전 풀 상태(v2: 체결 비율로 센 구간은 `execution_rate`), `price_gap_share`·`pre_trade_rate_product`·`basis`·v2 `execution_rate_markets` |
| `net_profit_start_token` 또는 `provisional_start_token_delta` | 문자열 | 확인된 순수익, 또는 자금 흐름 미확인 시 잠정 변화 |
| `gates` | 7개 키 -> `{status, detail, evidence}` | 필수 근거. `evidence` 는 원문 위치(`tx_hash`, `log_indices`, `response`) 목록 |
| `flash_loan_funding`, `flash_loan_is_only_open_gate` | bool | 상환 맞은 플래시론, 플래시론만 남은 보류 |
| `lp_redemption` | `{status, detail, legs, path, path_start_token, gain_token, net_profit_gain_token, gas_conversion, native_reconciliation}` | 보류 거래에 유동성 이벤트가 있을 때만 |
| `status` | 문자열 | 상태 5개 중 하나 |
| `reasons` | 목록 | 상태 이유 (`reverted`, `no_closed_cycle`, `no_swap`, `no_token_movement`, `undecoded_swaps_or_events`, `gain_closes_outside_swaps_via_liquidity_redemption`, `liquidation_event`, `<근거>:<상태>`, `lp_redemption`) |

### 4.2 `review_report.json` (`build_screen_report.py` 출력)

최상위 키: `criteria_version`, `generated_at`, `reference_sha256`, `code_sha256`(파일 9개), `reference_comparison`, `collection{to_block, chain_id, started_at}`, `checks_version`, `population`, `selected`, `scope`.

`population[]` (300개): `address`, `group`, `assessment`, `scoring{version, components, weights, score, threshold, calibrated, level, label, independent_reviewed_episodes, entrypoint_address_match, entrypoint_source, entrypoint_note}`, `automation_score`, `automation_signals`, `arbitrage_status`(`unverified`), `inspection`(2.3절 출력), `rules`, `flags`, `reasons`, `reason_codes`, `eth_back_coverage{candidates, estimated, ambiguous, unavailable, unobserved, source_recorded, source_missing}`, `records`, `outgoing`, `span_days`, `window`, `truncated`, `pages`, `common_start`, `cut_rows`, `unevaluable`, `limitations`, `hour_evenness`, `gap_median_s`, `distinct_peers_out`, `outgoing_by_hour_kst`, `nonce`, `fetched_at`, `to_block`, `source_sha256`, `episode_review`, `episode_review_sha256`, `episode_review_status`, `ground_truth_label`(null), `criteria_version`.
`--direct-evidence` 를 주면 주소마다 `direct_evidence{verifier, sha256, validated_tx_hashes}` 가 붙는다.

`selected[]` (10개): `previous{address, claimed_stage, outgoing, peak_daily_outgoing, same_token_gain_txs, source_hashes}`, `current`(population 항목 + `analysis_level`, `evidence_note`, `fund_flow`, `gain_audit`).

### 4.3 `screen_review.json` (`export_screen_review.py` 출력, 화면 `#/screen` 입력)

- `meta`: `source_file`, `source_sha256`, `criteria_version`, `checks_version`, `scoring_version`, `source_generated_at`, `exported_at`, `collection`, `scope`, `system_code_sha256`, `generator`, `raw_sources`.
- `counts`, `thresholds`, `weights`, `score_threshold`, `gates`, `limitations`, `unevaluable`.
- `representatives[]`: `address`, `previous_stage`, `current_group`, `previous`, `previous_source_hashes`, `gain_audit`, `fund_flow`.
- `addresses[]`: `address`, `group`, `label`, `score`, `components`, `entrypoint_match`, `entrypoint_note`, `independent_episodes`, `reasons`, `evidence_note`, `analysis_level`, `outgoing`, `records`, `span_days`, `window`, `truncated`, `pages`, `cut_rows`, `common_start`, `fetched_at`, `to_block`, `raw_source`, `activity`, `concentration`, `trades`, `same_token_gain_txs`, `eth_back_coverage`, `gates`(pending 이 아닌 것만), `evidence[]{kind, h, t, peer, block, time, moves[]{d, sym, token, raw, dec, cat, pos, ptr}}`.

### 4.4 `mockup-data/direct_evidence.json`

화면 `#/evidence` 와 주소 상세의 "거래 근거" 구역이 읽는 파일이다. `mockup-data/export_direct_evidence.py` 가 검증기 `results.json` 에서 만든다(재생성 방법은 `mockup-data/VERIFY.md` 2-1).

- `meta`: 생성 시각, 입력 파일 SHA-256, 검증기 버전
- `gates`: 7개 근거의 이름과 한 줄 설명
- `random300`: 300개 주소 전체의 상태별 거래 수
- `tokens`: 토큰 주소 -> 기호·소수 자릿수 (표시용)
- `addresses`: 주소별 상태 개수, 보류 사유 상위 6개, 검증·청산·LP 회수 거래의 상세(tx, 블록, 시간, 순환, 순증가·가스·순이익, 7개 근거의 상태·설명·로그 번호)
- `runs`: 기업 담당자가 알려 준 EOA 5개와 대조 주소의 대상별 상태 개수 (주소는 가림)
- `stage_changes`: 검증기를 켜서 v6 → 지금(v8) 단계가 바뀐 주소 `{address, v6_group, group, label, validated}`
- `previous`: 이전 검증기(v1) 결과 요약 `{verifier, runs{random300, known_arb5, controls}{transactions, counts}, sources}`
- `version_changes`: v7(검증기 v1) → v8(검증기 v2) 단계가 바뀐 주소 `{address, v7_group, group, validated_v1, validated_v2}`
- `meta.rules`: 검증기 규칙 이름 -> 설명, `meta.v7_report`: 비교에 쓴 v7 보고서

### 4.5 `answer_set/label_sheet.csv`

열 순서는 `collect_answer_set.SHEET_COLUMNS` 와 같다. 층과 검증기 예측은 넣지 않는다.

| 열 | 채우는 쪽 | 값 |
| --- | --- | --- |
| `id` | 스크립트 | `AS001`~`AS184` (풀의 블록·거래 순서대로 번호. 시트 행 순서는 섞여 있음) |
| `tx_hash` | 스크립트 | 거래 해시 |
| `block` | 스크립트 | 블록 번호 |
| `basescan_url` | 스크립트 | 탐색기 링크 |
| `label` | 라벨 작성자 | `arbitrage`, `not_arbitrage`, `liquidation`, `lp_redemption`, `unclear` |
| `liquidation` | 라벨 작성자 | 청산 이벤트가 있으면 1, 없으면 0 |
| `flash_loan` | 라벨 작성자 | 플래시론이 있으면 1, 없으면 0 |
| `note` | 라벨 작성자 | `unclear` 이유 등 |
| `labeler` | 라벨 작성자 | 작성자 이름 |

선정 정보는 `candidates.json`(`version`, `generated_at`, `code_sha256`, `to_block`, `seed`, `windows`, `swap_topics`, `rule`, `strata{pool, sampled, weight, by_window}`, `new_requests`, `cache_requests_by_method`, `candidates[]{id, tx_hash, block, tx_index, window, stratum, swaps, sender, to}`, `scope`)에 따로 있다.
현재 값은 풀 S1 293 / S2 34, 표본 150 / 34, 가중치(풀/표본) 1.953 / 1.000 이다.

### 4.6 `answer_set_eval.json` (`evaluate_answer_set.py` 출력, 화면 `#/evidence` 입력)

예비 라벨 기준이다. 전체 주소·해시는 싣지 않는다. 집합 이름: `answer_set`(정답셋 184건, 층 S1 150 · S2 34), `r300_validated`(300개 주소에서 검증기가 아비트라지로 낸 72건), `r300_other`(나머지 72건).

| 키 | 담은 내용 |
| --- | --- |
| `labels_source` | "독립 판정 에이전트 라벨(328건) + 원문 재판정 58건. 사람 라벨 아님" |
| `n` | 정답셋 거래 수(184, `unclear` 포함). 집합별 수는 `n_by_set`, `unclear` 수는 `unclear` |
| `by_stratum` | S1·S2 별 `n`, `pool`, `weight`, `final_arbitrage`, `validated`, `precision`, `recall`(`{k,n,value,ci}`), `hold_rate` |
| `confusion` | `S1`·`S2`·`r300_validated`·`r300_other` 별 `{최종 라벨: {검증기 상태: 건수}}` (라벨 5개 x 상태 5개) |
| `precision` | 정답셋+300개 주소 거래 합계의 정밀도(v2 150/150, v1 91/91). `precision_detail` 에 `answer_set`·`r300`·`combined` 각각 `{k,n,value,ci}` |
| `recall` | 정답셋 가중 없는 재현율(v2 46/71, v1 19/71). 보류는 미검출. `recall_detail`(`weighted` 포함), `recall_weighted`(S1 에 풀/표본 가중치 1.953 적용) |
| `hold_rate` | 정답셋에서 검증기 `hold` 비율 |
| `decisive_accuracy` | 정답셋에서 보류와 `unclear` 를 뺀 거래 중 맞은 비율 `{k,n,value,ci}` |
| `ci` | `precision`(합계), `recall`, `decisive_accuracy` 의 Wilson 95% 구간 |
| `hard_errors` | 검증기가 아님인데 실제 아비트라지, 또는 검증인데 아님인 거래: `id`, `set`, `tx`(마스크), `verifier`, `final_label`, `note`(재판정 메모) |
| `hold_reasons` | 재판정 행 중 검증기 `hold` 이고 실제 아비트라지인 거래의 `hold_reason_category` 별 건수 |
| `r300_implication` | `addresses_with_other_arbitrage`(`r300_other` 에서 최종 아비트라지가 있는 주소 수), `not_in_validated_addresses`(그중 검증된 에피소드가 없는 주소 수), `validated_addresses`, `new_addresses_masked` |
| `labeller_check` | 재판정 58건 중 독립 라벨러가 맞힌 수와 틀린 유형 |
| `versions` | `{v1, v2}` 각각 `all_labelled`(a)·`not_adjudicated`(b): `n`, `arbitrage`, `negative`, `precision`, `recall`, `hold_rate`, `false_positive`, `hard_false_negative`, `arbitrage_by_verifier`, `negative_by_verifier`. `unclear` 제외 |
| `blind_v2` | 2차 블라인드: `labels_source`, `n`, `n_new_validated`, `n_not_validated`, `new_validated_labels`, `not_validated_labels`, `precision_new_validated`, `false_positives`(`id`, 마스크 `tx`, `final_label`), `new_validated_now`, `not_validated_by_verifier`, `note`, `run1`(1회차 `n`, `precision_new_validated`, `false_positives`, `new_validated_now`). 입력이 없으면 키가 없다 |
| `generated_from` | 입력 파일의 SHA-256 (현재 버전 입력 + `v1_predictions`·`v1_random300` + 블라인드 키·라벨) |
| `notes` | 한계 한 줄 |

## 5. 상태 정의

같은 "보류"라도 단계마다 다른 상태다. 아래 표의 조건은 코드 그대로다.

### 5.1 주소 선별 단계 (`group`, `scoring.level`)

| 값 | 화면 이름 | 조건 |
| --- | --- | --- |
| `arbitrage_strong` | 아비트라지 정황 강함 | 인정 에피소드(직접 근거 검증기가 7개 모두 `met` 으로 낸 이 주소의 거래)가 해시가 겹치지 않게 2개 이상, 점수 ≥ 2, 매도 관측 부족 아님 |
| `arbitrage_episode` | 아비트라지 에피소드 근거 | 인정 에피소드 1개 이상이고 위 조건은 아님. 봇 여부는 보류 |
| `pending_data` | 판정 보류 | 인정 에피소드 없음, 매도 관측 부족(`trade_check.status=insufficient_observation`). 또는 공통 구간 행이 없음 |
| `automation_suspect` | 자동화 의심 | 위가 아니고 점수 ≥ 2 |
| `insufficient` | 근거 부족 | 그 밖. 정상 주소라는 뜻이 아님 |
| `error` | - | 수집·계산 실패 (`screen_addresses.py:466`) |

`arbitrage_status` 는 항상 `unverified` 다. `episode_review_status` 는 검토 입력이 있으면 `pending_independent_evidence_verification`, 없으면 `not_submitted`.

### 5.2 주소 선별 보조 상태

| 위치 | 값 | 조건 |
| --- | --- | --- |
| `inspection.trade_check.status` | `insufficient_observation` | 매도 후보 중 미조회·판단 불가·조회 실패·원문 누락이 1건 이상 |
| | `met` / `not_met` | R2 roundtrip 이 걸림 / 안 걸림 |
| `inspection.arbitrage_gates[].status` | `pending` | 주소 선별 단계에서는 7개 모두 항상 `pending` |
| | `met`, `alternative_observed` | 선정 10건에서 순증가 원문 검사로 첫 근거·마지막 근거만 바뀔 수 있음 (`build_screen_report.assemble`) |
| `eth_back_evidence[].status` | `estimated` | 영수증과 직전·해당 블록 잔고를 받아 계산함 |
| | `ambiguous` | 같은 블록에 이 주소의 다른 이동이 있음, 또는 영수증·L1 수수료 누락이나 해시 불일치 |
| | `unavailable` | 요청 실패 |
| `rules.verdict` (PoC 규칙 엔진) | `판정 보류` 등 | 2.13절. 주소 단계(`group`)와 별개인 규칙 엔진 문구다 |

### 5.3 직접 근거 검증기 (`episodes[].status`)

| 값 | 조건 |
| --- | --- |
| `liquidation` | 영수증에 청산 이벤트가 있음 (Aave `LiquidationCall`, Compound Comet `AbsorbDebt`·`AbsorbCollateral`·`BuyCollateral`, Morpho Blue `Liquidate`, Compound V2 `LiquidateBorrow`). 다른 근거보다 먼저 |
| `arbitrage_validated` | 청산이 아니고 필수 근거 7개가 모두 `met` |
| `not_arbitrage` | 실행 실패. 또는 `not_met` 근거가 있고, 자금 흐름 근거가 `met`/`not_met` 으로 정해졌거나 순환이 있으면서 주체의 모든 전송이 설명됨 |
| `lp_redemption` | `decide` 결과가 `hold` 이고 유동성 이벤트가 있으며 다음 6개가 모두 맞음: 스왑이 다 해석됨, 주체에게 지급한 유동성 회수 다리가 있음, 주체가 정확히 한 토큰에서만 이득, 회수 다리를 지나는 닫힌 토큰 경로가 있음, 주체 전송이 스왑·플래시론 상환·회수 다리로 모두 설명되고 네이티브 잔고가 맞음, 이득이 가스비보다 큼. 아비트라지가 아닌 별도 유형 |
| `hold` | 위 어디에도 해당하지 않음. 근거가 남아 결론을 내지 않음. 아비트라지라는 뜻도, 아니라는 뜻도 아님 |

근거 상태: `met`(원문으로 확인), `not_met`(원문으로 아님을 확인), `pending`(확인하지 못함), `alternative_observed`(대안 설명 근거에서 청산·플래시론·유동성·대출 등 다른 설명이 될 이벤트가 보임).

### 5.4 판정 기준 v2 (`criteria_case_results.json`)

| 위치 | 값 | 조건 |
| --- | --- | --- |
| `status` | `hold` (판단 보류) | 근거 조건 중 True 가 아닌 것이 있음, 또는 `rule_status=pending` |
| | `arbitrage_candidate` (아비트라지 후보) | 근거 조건이 모두 True 이고 수치 조건 6개가 모두 통과 |
| | `criteria_not_met` (기준 미충족) | 근거 조건이 모두 True 이고 수치 조건에 실패가 있음. 일반 매매나 운영자 의도를 확정하지 않음 |
| `rule_status` | `not_met` / `pending` / `met` | 수치 조건에 실패가 하나라도 / 실패 없이 값 없음이 하나라도 / 모두 통과 |
| `checks[].passed` | True / False / None | 통과 / 실패 / 값 없음 |
| 연결 `selection_reason` | `only_candidate`, `closer_in_time_and_quantity`, `alternative_selected`, `ambiguous` | 2.8절 |
| `candidate_link` | True / False / None | 선택됨 / 다른 후보가 선택됨 / 미결정 |

### 5.5 정답 라벨 (`label_sheet.csv` 의 `label`)

`arbitrage`, `not_arbitrage`, `liquidation`, `lp_redemption`, `unclear`. 정의는 [LABEL_GUIDE.md](LABEL_GUIDE.md).

### 5.6 이전 단계의 상태 (참고)

`data-pipeline/pipeline.py`·`schema.sql` 의 검토 DB 에는 다른 상태 값이 있다. 검토 라벨 `positive`/`negative`/`unknown`, 에피소드 유형 `atomic_arb`/`cross_chain_arb`/`non_arb`/`other_suspect`/`unknown`, 사례 평가 `evidence_supported`/`contradicted`/`additional_data_needed`(없으면 `not_analyzed`). 위 단계들의 상태와 섞어 쓰지 않는다.
