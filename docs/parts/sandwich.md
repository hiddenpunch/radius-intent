# 샌드위치 탐지 (갈래 D) 상세 명세와 사용법

기준 커밋 `aa50291`. 통합 단계에서 `docs/SPEC.md`(2절 모듈, 3절 파라미터, 4절 데이터 형식)와 `docs/USER_MANUAL.md`(2절 화면, 3절 다시 돌리는 법)에 나눠 합친다.
형식은 SPEC 과 같다. 함수 이름과 인자는 코드 시그니처 그대로 적고, 주소는 `0x1234…abcd` 처럼 앞뒤만 적는다.
결과 숫자와 해석은 `data-pipeline/reports/SANDWICH.md` 에 있다.

## 용어 (SPEC 용어 표에 더할 것)

| 용어 | 뜻 |
| --- | --- |
| 샌드위치 | 같은 블록·같은 풀에서 공격자가 앞서 사고(앞), 다른 사람이 같은 방향으로 거래하고(피해자), 공격자가 산 만큼 되파는(뒤) 거래 3건 이상의 묶음. 되판 양이 산 양과 1 ± 0.0001 배 안이고, 처음 낸 토큰보다 많이 돌려받아야 한다 |
| 닫힌 왕복 (이익 없음) | 샌드위치 모양과 되판 비율은 맞지만 같은 토큰 순증가가 0 이하인 묶음. 샌드위치로 세지 않고 따로 센다 |
| 느슨한 왕복 | 되판 비율 조건을 1 ± 0.1 로 푼 묶음. arXiv:2601.19570 의 "strong signature"(±10%)와 견주려고만 센다 |
| 백런 (백런 모양) | 어떤 거래 바로 다음 거래(거래 순서 +1)가 다른 주체에서 같은 풀을 반대 방향으로 거래한 것. 순환이 없으면 일반 사용자의 반대 거래일 수도 있어 화면에서는 "백런 모양"이라 부른다 |
| 백런 아비트라지 | 백런 거래 안에 그 풀을 지나는 닫힌 토큰 순환(서로 다른 시장 2개 이상)이 있는 것 |
| 끼어들 기회 | 같은 블록·같은 풀에서 거래 2건 이상, 송신 EOA 2개 이상이 거래한 (블록, 풀) 묶음 |
| 순서 섞은 대조 (귀무모형) | 블록 안 거래 순서만 무작위로 섞고(스왑·풀·주체·방향은 그대로) 다시 센 샌드위치 수 |
| 공격자 묶음 | 앞·뒤 거래의 송신 EOA 와, 공개 진입점이 아닌 호출 컨트랙트(봇)를 합친 주소 묶음 |
| 스왑 해석 확인 | 공격자 묶음의 시작 토큰 Transfer 합계가 스왑으로 계산한 순증가와 같은지. 해석 점검이며 공격자가 그만큼 가졌다는 뜻이 아니다 |
| 밖으로 나간 ETH (지급) | 공격자 묶음의 블록 전후 ETH 잔액·WETH 변화로 잰, 가스 말고 묶음 밖으로 나간 ETH. 받는 쪽은 trace 가 없어 보지 못한다(블록 생산자 직접 지급으로 추정) |

## 1. 흐름에서의 위치

```
블록 영수증(eth_getBlockReceipts) -> 스왑 해석(direct_evidence 함수) -> 샌드위치·백런 판정 -> 토큰·손익(패턴 거래만 eth_call) -> 화면
```

| 단계 | 입력 | 처리 | 출력 | 파일 |
| --- | --- | --- | --- | --- |
| D-1. 샌드위치 탐지 | 블록 번호 목록(실행 4개, `RUNS`) | 블록마다 영수증을 받아 스왑을 풀 안 방향으로 해석하고 샌드위치·백런을 찾음. 찾은 거래만 실제 토큰을 읽어 같은 토큰 순증가·가스 뺀 손익·스왑 해석 확인·WETH 풀기를 보고, 샌드위치는 공격자 묶음의 블록 전후 잔액(`eth_getBalance`)으로 밖으로 나간 ETH 와 가스·지급 뺀 손익 | `radius-data/sandwich/<실행>.json`, `summary.json`, `requests_log.jsonl`, 원문 캐시 `cache/<체인>/responses/` | `data-pipeline/sandwich.py` |
| D-2. 화면 내보내기 | D-1 의 실행 결과 4개 | 요약 수치를 옮기고, 이더리움 사례는 거래 해시 전체·주소 가림, Base 는 개수만 | `mockup-data/sandwich.json` | `mockup-data/export_sandwich.py` |
| D-3. 화면 | `sandwich.json` | `#/sandwich` 화면 | `site/index.html` 안 | `mockup-data/app/js/72-sandwich.js` |

다른 단계와의 연결:

- 스왑 해석은 직접 근거 검증기와 같은 함수(`classify_logs`, `decode_any_swap`, `decode_vault_swap`, `Verifier.decode_swaps`)를 쓴다. 같은 Swap 시그니처(Uniswap V2·Aerodrome V2·V3 호환·Pancake V3·Uniswap V4·Balancer V3)만 본다.
- 실행 `random300_validated` 는 직접 근거 검증기 v2 결과(`radius-data/direct_evidence/random300_v2/results.json`)에서 `arbitrage_validated` 거래의 블록을 읽고, 그 거래가 샌드위치·백런에서 맡은 역할을 센다(대안 설명 검사 보강). 검증기 판정은 바꾸지 않는다.
- 실행 `answer_set` 은 정답셋 후보(`radius-data/answer_set/candidates.json`)의 구간 3개(60블록)를 읽는다. 라벨은 쓰지 않는다.

## 2. 모듈별 명세

### 2.1 `data-pipeline/sandwich.py` (버전 `sandwich-v2`)

v1 → v2 (리뷰 반영): 체인 WETH 의 Deposit/Withdrawal 반영, 블록 전후 잔액으로 밖으로 나간 ETH 측정, 거래별 수수료 단가, `union_sandwiches` 의 한 스왑 한 번 사용, 1e-3 근처 왕복 수, 온라인 요청 기록. 판정 규칙과 건수는 같다.

블록 하나의 영수증만으로 샌드위치와 백런을 판정한다. 방향 판정은 한 풀 안에서만 필요하므로 자리표시 토큰(`token0`/`token1`)으로 하고, 실제 토큰은 판정된 거래에서만 `eth_call` 로 읽는다.

원문 접근:

| 함수·클래스 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `ChainSource(out, chain, key=None, offline=False, transport=None)` | 캐시 폴더, 체인(`base`/`eth`), 키, 오프라인 여부, 시험용 전송 함수 | 객체 | `direct_evidence.Source` 와 같은 바이트 그대로 캐시. 캐시 키에 체인 표시(`alchemy:base-mainnet`/`alchemy:eth-mainnet`)를 넣어 체인끼리 섞이지 않는다 |
| `ChainSource.fetch(self, request)` | 요청 | 응답 바이트 | 모든 스레드를 합쳐 요청 시작 간격 0.2초(초당 5건 이하). 429·5xx 는 `min(60, 2^시도)`초 × 0.5~1 무작위로 최대 10회 재시도. 끝내 실패하면 캐시에 저장하지 않고 오류(다시 돌리면 다시 요청). 그 밖의 HTTP 오류는 오류 본문을 증거로 저장. 키·URL 은 오류 문구와 캐시에 남기지 않는다 |
| `ChainVerifier(src, to_block, position_manager)` | 원문, 고정 블록, V4 PositionManager | 객체 | `Verifier` 와 같고, V4 풀 키만 체인별 PositionManager 에서 읽는다(`keccak(abi.encode(key)) == pool id` 확인은 같음) |

판정 (네트워크 없음, 테스트 대상):

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `fee_of(r)` | 영수증 | 정수 (wei) | 송신자가 낸 수수료 `gasUsed × effectiveGasPrice + l1Fee` |
| `block_swaps(block, receipts)` | 블록 번호, 그 블록의 영수증 목록 | (스왑 목록, 집계) | 성공한 거래의 Swap 로그마다 한 줄: 송신 EOA, 호출 컨트랙트(`to`), 거래 순서, 로그 번호, 시장, 낸·받은 토큰(자리표시)과 양, 가스비(`fee_of`), 수수료 단가(`gas_price_wei` = `effectiveGasPrice`). 해석 못 한 로그는 `decode_errors` 로 센다 |
| `same_party(a, b, excluded=ENTRY_POINTS)` | 스왑 2개 | 참/거짓 | 송신 EOA 가 같거나, 호출 컨트랙트가 같고 공개 진입점이 아님 |
| `find_sandwiches(swaps, key="eoa", tolerance=CLOSURE_TOLERANCE, excluded=ENTRY_POINTS)` | 스왑, 공격자 기준(`eoa`/`contract`), 되판 비율 허용 오차 | 닫힌 묶음 목록 | (블록, 시장)마다 거래 순서로 정렬해, 앞 F 마다 같은 공격자의 반대 방향 뒤 B 를 찾는다. 사이에 F 와 같은 방향인 다른 주체 거래가 1건 이상 있어야 하고, `B 에서 판 양 ÷ F 에서 산 양` 이 1 ± 허용 오차여야 한다. 스왑은 한 번만 쓴다. `gain` = B 에서 받은 양 − F 에서 낸 양(같은 토큰), `is_sandwich` = gain > 0 |
| `union_sandwiches(swaps, tolerance=CLOSURE_TOLERANCE, excluded=ENTRY_POINTS)` | 같음 | 묶음 목록 | EOA 기준, 컨트랙트 기준 순으로 찾는다. 한 스왑(거래, 로그 번호)은 두 기준을 통틀어 앞·뒤로 한 번만 쓴다: 컨트랙트 기준 묶음이 EOA 기준 묶음의 앞·뒤를 다시 쓰면 버린다(같은 묶음을 두 번 찾은 경우 포함) |
| `find_backruns(swaps, excluded=ENTRY_POINTS, skip_backs=())` | 스왑, 샌드위치 뒤 거래 해시 | 백런 목록 | 한 풀에서 연달아 나온 스왑 A, B 중 B 가 바로 다음 거래(순서 +1)이고 다른 주체이며 반대 방향인 것. 샌드위치의 뒤 거래는 뺀다 |
| `opportunities(swaps)` | 스왑 | 정수 | 끼어들 기회 수 |
| `fee_segments(receipts)` | 한 블록의 영수증 | {거래 순서: 조각 번호} | 이웃한 사용자 거래 사이에 `effectiveGasPrice` 가 오르는 곳마다 새 조각(입금 거래 `0x7e` 는 건너뜀). 블록 안 기본 수수료는 같으므로 우선순위 수수료가 다시 높아진 곳이다. Base 는 2초 블록을 200ms Flashblock 10개로 만들고 각 조각 안을 수수료 순으로 세우므로 조각 = 추정 Flashblock. 이더리움에서는 시간 뜻이 없다 |
| `segment_spread(stats)` | 실행 집계 | `{median, min, max, blocks_with_10}` | 블록당 조각 수 분포 |
| `shuffled_control(swaps, rounds=NULL_ROUNDS, seed=NULL_SEED, excluded=ENTRY_POINTS)` | 스왑 | 회차별 샌드위치 수 | 순서 섞은 대조. 시드 고정이라 다시 돌려도 같다 |
| `eth_in_base(wei, front, weth)` | ETH 양, 앞 스왑, 체인 WETH | (양 또는 없음, 근거) | 시작 토큰이 ETH/WETH 면 그대로, 상대 토큰이 ETH/WETH 면 앞 거래 체결 비율로 시작 토큰 단위로 환산. 둘 다 아니면 없음 |
| `money(front, back, weth)` | 실제 토큰을 넣은 앞·뒤 스왑, 체인 WETH | 손익 dict | `gain_raw`, `gas_wei`(앞·뒤 가스비 합), `gas_in_base`(`eth_in_base`), `net_raw`, `profitable`, `leftover_other_raw`(앞에서 산 양 − 뒤에서 판 양). 환산 못 하면 `net_raw=None` |
| `weth_wraps(logs, weth, accounts)` | 영수증 로그, 체인 WETH, 주소 묶음 | (감싼 wei, 푼 wei) | 체인 WETH 가 낸 Deposit/Withdrawal 중 묶음 주소 것. `classify_logs` 는 Base WETH 만 알아서 따로 읽는다(WETH9 는 둘 다 Transfer 를 내지 않음) |
| `attacker_delta(receipts, accounts, weth)` | 앞·뒤 영수증, 공격자 묶음, 체인 WETH | `{transfers, deposit_wei, withdrawal_wei, weth_change}` | `transfers`: Transfer 로그로 본 토큰별 순변화. `weth_change` = WETH Transfer 순변화 + 감싼 양 − 푼 양(`direct_evidence.wrap_adjusted` 와 같은 방식, 체인 WETH). 시작 토큰 `transfers` 가 gain 과 같으면 `transfer_matches_swaps=True`(스왑 해석 확인) |
| `eth_payout(m, delta, flow, weth, legs_only=True)` | 손익, `attacker_delta`, `balance_flow`, 체인 WETH, 앞·뒤에 다른 스왑 없음 | 정수(wei) 또는 없음 | 밖으로 나간 ETH = 기대 변화 − 실제 변화. 기대 = 시작 토큰이 ETH/WETH 면 gain + 상대 토큰이 ETH/WETH 면 `leftover_other_raw`(아니면 0). 실제 = `flow.kept_wei` + `delta.weth_change`. 묶음 거래가 블록에 앞·뒤 2건뿐이고, `legs_only` 이고, 시작 토큰 Transfer 순변화가 gain 과 같을 때만 값을 낸다 |
| `cycle_view_for(swaps, weth)` | 스왑, 체인 WETH | 스왑 | `direct_evidence.cycle_view` 와 같되 체인의 WETH 로 네이티브 ETH 를 합친다 |
| `membership(hashes, sandwiches, loose, backruns)` | 거래 해시, 판정 결과 | `{transactions, with_role, roles, examples}` | 주어진 거래가 맡은 역할: `sandwich_front/back/victim`, `closed_round_trip_*`, `loose_*`, `backrun_arbitrage`, `backrun_adjacent`, `backrun_target` |
| `ratio(k, n)` | 개수 | `{k, n, value, ci}` | `ci` 는 Wilson 95% 구간(`evaluate_answer_set.wilson`) |

실행 (원문 필요, 캐시 사용):

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `token_meta(src, token, block, weth)` | 원문, 토큰, 블록 | `{symbol, decimals}` | `decimals()`, `symbol()`(문자열 또는 bytes32) `eth_call`. 표시용 |
| `balance_flow(src, block, receipts, accounts)` | 원문, 블록, 그 블록 영수증, 공격자 묶음 | `{group_transactions, balance_change_wei, fees_wei, kept_wei}` 또는 없음 | 묶음 주소마다 `eth_getBalance` 를 블록과 블록 −1 에서 읽어 합한 변화 + 그 블록에서 묶음 EOA 가 낸 수수료 = 가스 말고 남은 ETH(`kept_wei`). `group_transactions` 는 묶음이 보내거나 받은 영수증 수. 잔액을 못 읽으면 없음 |
| `real_swaps(verifier, receipt)`, `with_real(s, real)` | 검증기, 영수증 | 로그 번호별 실제 토큰 스왑 | `Verifier.decode_swaps` + `decode_vault_swaps` |
| `prefetch(src, blocks, workers, progress=print)` | 원문, 블록, 스레드 수 | 없음 | 온라인일 때만 영수증을 스레드 여러 개로 미리 받는다(간격은 `ChainSource` 가 지킨다) |
| `run_blocks(src, chain, blocks, to_block, progress=print, workers=1)` | 원문, 체인, 블록 목록, 고정 블록 | (스왑, 집계, 샌드위치, 느슨한 왕복, 백런) | 블록마다 판정. 샌드위치는 앞·뒤 거래의 실제 토큰·손익·스왑 해석 확인·WETH 풀기(`wraps`)·토큰 기호와 앞·피해자·뒤의 조각 번호(`segments`, `front_victim_same_segment`)를 붙인다. 순증가가 있는 샌드위치만 `balance_flow`(잔액 요청)와 `eth_payout` 으로 밖으로 나간 ETH·가스·지급 뺀 손익을 붙인다. 백런은 백런 거래의 순환을 붙인다 |
| `summarize(chain, blocks, swaps, stats, sandwiches, loose, backruns, null_counts)` | | 요약 dict | 4.1 의 `summary` |
| `plan_blocks(root, name)` | radius-data, 실행 이름 | (블록, 고정 블록, 검증 거래 해시 또는 없음) | `RUNS` 의 범위, 정답셋 구간, 검증 거래 블록 |
| `logged_requests(out, name)` | `<root>/sandwich`, 실행 이름 | 기록 목록 | `requests_log.jsonl` 에서 그 실행의 온라인 호출 기록 |
| `run(root, name, key, offline, workers, progress=print)` | | 결과 dict | 한 실행을 돌려 `<root>/sandwich/<name>.json` 에 쓴다. 온라인이면 `requests_log.jsonl` 에 `{run, at, new_requests, http_requests, source}` 한 줄을 더하고, 오프라인이면 더하지 않는다. 결과의 `online_requests` 는 그 실행의 기록 전부 |
| `cache_requests(out)` | `<root>/sandwich` | {체인: {메서드: 개수}} | 캐시에 저장된 응답 수(= 성공한 새 요청 수). 재시도는 저장하지 않으므로 세지 않는다 |
| `main()` | 명령행 | 파일 | 아래 CLI. 끝에 `summary.json`(실행별 요약, 실행별 `online_requests`, 이번 호출의 요청 수, `cache_responses`)을 다시 쓴다 |

CLI: `sandwich.py [--root RADIUS_DATA] [--only NAME ...] [--offline] [--workers N]`.
기본값은 `--root <레포>/radius-data`, 실행 4개 전부, `--workers 3`. 워크트리에서는 `--root` 로 원래 체크아웃의 `radius-data` 를 준다.
키는 `RADIUS_ENV_FILE` 이 가리키는 `.env` 의 `ALCHEMY_API_KEY`(`direct_evidence.env_key`).

판정 규칙을 고른 이유:

- 같은 블록만 본다. 블록이 1초 이하인 체인에서 블록을 넘는 샌드위치를 허용하면 거짓 샌드위치가 생긴다는 Dune Spellbook PR #9987 의 수정과 같은 이유다(`base-mev-check.md` 6.3).
- 되판 비율 1 ± 1e-4 는 2026-09-18 이더리움 1시간의 비율 분포에서 1 ± 1e-3 구간이 비어 있던 골에서 정했다(`base-mev-check.md` 4.2). 같은 표본을 이 모듈로 다시 돌린 결과는 SANDWICH.md.
- 공격자를 컨트랙트로도 보는 것은 앞·뒤에 다른 EOA 를 쓰는 봇을 잡기 위해서다. 공개 진입점(`ENTRY_POINTS`)은 누구나 부르므로 공격자 동일성에 쓰지 않는다.
- 밖으로 나간 ETH 를 잔액으로 재는 것은 블록 생산자 직접 지급이 내부 거래라 로그에 없기 때문이다(무료 플랜은 trace 불가). 잔액은 블록 전체 값이라, 묶음의 다른 거래나 앞·뒤 거래 안의 다른 스왑이 섞이면 재지 않는다. 2026-09-18 이더리움 1시간에서 잰 26건 중 24건이 정확히 0 wei 로 맞아떨어져 계산이 닫힌다는 것을 확인했다.

### 2.2 `mockup-data/export_sandwich.py`

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `mask(address)` | 주소 | 문자열 | 앞 6자·끝 4자 (`direct_evidence.mask` 와 같은 규칙) |
| `amount(raw, decimals)` | 원시 수량, 소수 자릿수 | 문자열 또는 없음 | 유효 숫자 6자리. 자릿수를 모르면 원시 값 |
| `leg(s, meta, role)` | 스왑, 토큰 정보, 역할 | dict | 거래 해시 전체, 순서, 주소(가림), 낸·받은 토큰 기호와 수량 |
| `market_label(market)` | 시장 키 | 문자열 | V4(`PoolManager:풀 ID`)는 풀 ID 를, 나머지는 풀 주소를 가려서 |
| `gwei(wei)` | 수수료 단가 | 문자열 | gwei, 유효 숫자 3자리 |
| `case(t)` | 샌드위치 1건 | dict | 풀 이름(시작/상대 토큰), 같은 토큰 순증가·가스·가스 뺀 손익(시작 토큰 단위), 푼 WETH(`unwrapped_eth`, 순증가 대비 `unwrapped_share`), 밖으로 나간 ETH(`payout_eth`), 가스·지급 뺀 손익(`net_after_payout`, `profitable_after_payout`), 되판 비율, 스왑 해석 확인, 단계 목록(단계마다 수수료 단가 `gas_gwei`) |
| `base_hit(t)` | Base 샌드위치 1건 | dict | 거래 해시·주소 없이 블록, 풀 종류, 순서 간격, 조각 번호, EOA 분리 여부, 같은 토큰 순증가 |
| `pick_case(cases)` | 사례 목록 | 1건 | 화면 흐름용: 가스·지급 뺀 손익이 있고 이익·스왑 해석 확인 일치·시작 토큰 WETH 중 가스·지급 뺀 순이익 최대. 없으면 첫 건 |
| `export(root)` | radius-data | dict | 4.2 형식 |

CLI: `export_sandwich.py [--root RADIUS_DATA] [출력 경로]`. 기본 출력 `mockup-data/sandwich.json`.

### 2.3 화면 `#/sandwich` (`mockup-data/app/js/72-sandwich.js`)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `renderSandwich()` | `D.sandwich` | `#main` HTML | 요약 숫자 5개, 왜 Base 에서 0에 가까운지, 이더리움 사례 1건 흐름, 실행별 결과 표, 이더리움 사례 표(Etherscan 링크), 검증된 아비트라지의 역할, 판정 규칙, 한계 |
| `swFlowHtml(c, chain)` | 사례, 체인 | HTML | 앞서 사기 → 피해자 거래 → 뒤따라 팔기(단계마다 수수료 단가)와 손익 표(순증가, 가스비, 가스 뺀 손익, 밖으로 나간 ETH, 가스·지급 뺀 손익, 되판 비율, 스왑 해석 확인) |
| `swOrderNote(c)` | 사례 | HTML | 앞 거래 수수료 단가가 피해자보다 낮으면 "번들로 순서를 샀다"는 설명, 아니면 빈 문자열 |
| `swPayoutText(c)` | 사례 | HTML | 밖으로 나간 ETH 설명: 잴 수 없음 / 0 / 푼 WETH 와 순증가 대비 비율, 블록 생산자 지급 추정(받는 쪽 미확인) |
| `swRunRow(r)`, `swCaseRows(cases)`, `swValidatedHtml(r)` | | HTML | 표 줄, 역할 목록 |
| `swBaseHitsHtml(b, e)` | Base·이더리움 실행 | HTML | 블록당 조각 수와, Base 에서 규칙에 걸린 건의 순서 간격·조각 번호. 앞 거래가 피해자보다 앞선 조각이면 피해자를 보고 끼어든 것으로 보기 어렵다고 설명하고, 조각이 추정값이며 예측 가능성은 배제 못 한다는 단서를 붙인다 |
| `swPct`, `swCi`, `swAmt`, `swTx` | | 문자열 | 백분율, Wilson 구간, 수량+기호(모르면 "원시 단위"), 탐색기 링크(이더리움은 Etherscan) |

공유 파일에 더한 줄: `10-router.js` 경로 1줄, `00-core.js` 사이드바 1줄, `build_mockup.py` 불러오기 2줄 + `data` 키 1개 + `story.html` 에서 비우기.

## 3. 파라미터 표

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| 되판 비율 허용 오차 | 1/10,000 | 비율 | `data-pipeline/sandwich.py:52` | 2026-09-18 이더리움 1시간 분포의 빈 구간(1 ± 1e-3) 안 (`base-mev-check.md` 4.2) |
| 느슨한 허용 오차 | 1/10 | 비율 | `sandwich.py:57` | arXiv:2601.19570 의 strong signature(±10%). 비교용으로만 센다 |
| 근처 왕복 경계 | 1/1,000 | 비율 | `sandwich.py:58` (`NEAR_TOLERANCE`) | 1e-4 < 비율 차 ≤ 1e-3 인 느슨한 왕복 수(`loose_near`). 기준이 이더리움 빈 구간에서 왔으므로 Base 에서 기준 근처가 얼마나 있는지 보려고 센다 |
| 요청 시작 간격 | 0.2 | 초 | `sandwich.py:59` | 같은 키를 다른 작업과 나눠 쓰므로 초당 5건 이하 |
| 재시도 | 10회, 대기 `min(60, 2^시도)` × 0.5~1 | 회, 초 | `sandwich.py:60,128` | 429 지수 백오프. 탐색값, 근거 없음 |
| 순서 섞은 대조 | 10회, 시드 20261114 | 회 | `sandwich.py:62` | 작성 날짜 시드. 회수는 탐색값 |
| 공개 진입점 | `direct_evidence.PUBLIC_ROUTERS` 10개 + 이더리움 Uniswap Universal Router `0x66a9…af`, V2 Router02 `0x7a25…488d`, SwapRouter02 `0x68b3…fc45` | 주소 | `sandwich.py:73` | 손으로 적은 목록. 빠진 라우터가 있을 수 있다(되판 비율 조건이 남은 오탐을 막는다) |
| 체인 설정 | Base: WETH `0x4200…0006`, V4 PositionManager `0x7c5f…9bdc`, 블록 2초. 이더리움: WETH `0xc02a…6cc2`, V4 PositionManager `0xbd21…ee9e`, 블록 12초 | | `sandwich.py:64` | 공식 배포 주소. V4 키는 풀 ID 해시로 다시 확인. WETH 는 Deposit/Withdrawal 읽기에도 쓴다 |
| Base 1시간 | 51,454,088 – 51,455,913 (1,826블록) | 블록 | `sandwich.py:80` (`RUNS`) | `base-mev-check.md` 와 같은 구간 (옛 스크립트와 견주려고) |
| 이더리움 1시간 | 26,001,213 – 26,001,512 (300블록) | 블록 | `sandwich.py:80` | 비슷한 시간대 (2026-09-18 01:52–02:52 UTC, Base 구간보다 20분 먼저 시작해 40분 겹침) |
| 정답셋 구간 | `answer_set/candidates.json` 의 W1·W2·W3 (60블록) | 블록 | `sandwich.py:89` | 정답셋과 같은 블록 |
| 검증 거래 | `direct_evidence/random300_v2/results.json` 의 `arbitrage_validated` | 거래 | `sandwich.py:86` | 화면이 쓰는 검증기 v2 결과 |
| 요청 기록 | `requests_log.jsonl` | 파일 | `sandwich.py:88` (`REQUESTS_LOG`) | `--offline` 재실행이 요청 수를 0 으로 덮지 않게 온라인 호출만 한 줄씩 남긴다 |
| 잔액 측정 대상 | 순증가가 있는 샌드위치의 공격자 묶음, 블록과 블록 −1 | | `run_blocks` | 주소당 `eth_getBalance` 2건. 리뷰 뒤 추가 요청 178건(이더리움 168, Base 10) |
| 토큰 조회 블록 | Base·이더리움 1시간: 구간 끝 블록. 정답셋·검증 거래: 각 파일의 `to_block`(53,182,362) | 블록 | `plan_blocks` | 고정 블록이라 다시 돌려도 캐시가 맞는다 |

## 4. 데이터 형식

### 4.1 `radius-data/sandwich/<실행>.json` (레포 밖, 전체 주소 포함)

- `version`, `generated_at`, `name`, `label`, `chain`, `first_block`, `last_block`, `to_block`, `block_times`(첫·끝 블록 시각, 초)
- `code_sha256`(sandwich.py), `new_requests`(이 호출에서 새로 캐시에 넣은 응답 수, 오프라인이면 0), `http_requests`(이 호출의 재시도 포함 HTTP 요청 수), `online_requests`(`requests_log.jsonl` 의 그 실행 기록 전부: `run`, `at`, `new_requests`, `http_requests`, `source`), `closure_tolerance`, `loose_tolerance`
- `summary`: `blocks`, `transactions`, `failed`, `swap_transactions`, `swap_logs`, `decoded_swaps`, `decode_errors`, `markets`, `opportunities`, `sandwiches`, `closed_round_trips_without_gain`, `sandwich_by_key`, `sandwich_attackers`, `sandwich_victims`(피해자 거래 수, 거래 단위), `sandwich_adjacent`(앞·뒤 순서 차이 2), `sandwich_front_victim_same_segment`(앞과 피해자가 같은 조각), `segments_per_block`, `sandwich_split_eoa`, `sandwich_kinds`, `transfer_matches_swaps`, `profit_priced`, `profitable_after_gas`(`ratio`), `unwrapped`(공격자 묶음이 WETH 를 푼 양 > 감싼 양인 샌드위치 수), `payout_measured`, `payout_positive`, `profit_priced_after_payout`, `profitable_after_payout`(`ratio`), `front_cheaper_than_victims`(앞 거래 수수료 단가 < 피해자 최저), `loose_round_trips`, `loose_near`(1e-4 < 비율 차 ≤ 1e-3), `backruns_adjacent`, `backrun_arbitrage`, `backrun_per_block`, `per_block`·`per_opportunity`(`ratio`, Wilson 95%), `null_model{rounds, seed, counts, mean}`, `per_day_upper`(블록당 Wilson 상한 × 하루 블록 수)
- `sandwiches[]`: `block`, `market`, `kind`, `detected_by`, `attacker`, `closure`, `index_gap`, `segments{front, victims, back}`, `front_victim_same_segment`, `is_sandwich`, `front`·`back`·`victims[]`(거래 해시·순서·EOA·컨트랙트·토큰·양·가스비·수수료 단가 `gas_price_wei`), `money{base_token, other_token, gain_raw, gas_wei, gas_in_base, gas_basis, net_raw, profitable, leftover_other_raw, payout_wei, payout_in_base, net_after_payout_raw, profitable_after_payout, base_token_meta, other_token_meta}`, `transfer_delta_base`(시작 토큰 Transfer 순변화), `transfer_matches_swaps`(스왑 해석 확인), `wraps{deposit_wei, withdrawal_wei, unwrapped_wei, weth_change_wei}`, `eth_balance{group_transactions, balance_change_wei, fees_wei, kept_wei}`(순증가가 있는 샌드위치만), `explorer`. `payout_in_base` 는 `max(payout_wei, 0)` 을 시작 토큰으로 환산한 값이다(음수 지급은 손익에 더하지 않는다)
- `loose[]`: 느슨한 왕복(앞·뒤·사이 거래 해시, 비율, gain)
- `backruns[]`: `target`, `backrun`(스왑), `cycle`(참이면 백런 아비트라지), `cycle_markets`
- `validated_check`(실행 `random300_validated` 만): `membership` 출력

`summary.json` 은 실행별 `summary`·`online_requests` 와 이번 호출의 요청 수, `cache_responses` 를 모은 것이다.
`requests_log.jsonl` 은 온라인 호출마다 한 줄이다. 이 기록이 생기기 전의 첫 온라인 실행 4개는 실행 출력과 `online_base_run.log` 에서 되살린 값이고, `source` 에 출처를 적었다.

### 4.2 `mockup-data/sandwich.json` (레포, 화면 `#/sandwich` 입력)

- `meta`: `version`(실행 결과의 버전), `exported_at`, `code_sha256`, `inputs`(실행별 파일·SHA-256·코드 SHA-256·생성 시각), 허용 오차, `cache_responses`(체인·메서드별 캐시 응답 수 = 성공한 새 요청 수)
- `runs.<실행>`: 4.1 `summary` 의 화면용 키, `label`, `chain`, 블록 범위, `start_utc`·`end_utc`·`minutes`
- `runs.eth_1h.cases[]`: 이더리움 샌드위치 전부(거래 해시 전체, 주소는 가림), `runs.eth_1h.case`: 흐름에 쓰는 1건, `runs.eth_1h.weth_net`: 시작 토큰이 WETH 인 건의 가스 뺀 손익 중앙값·합계(ETH)와, 그중 밖으로 나간 ETH 까지 잰 건(`paid_n`)의 가스만 뺀 합계(`paid_total_gas_only`)·지급까지 뺀 합계(`paid_total`). 합계는 유효 숫자 6자리로 반올림한 값을 더한 것이다
- `runs.random300_validated.validated_check`: 역할별 개수만 (거래 해시 없음)
- `runs.<Base 실행>.hits[]`: 규칙에 걸린 Base 건의 모양(`base_hit`). Base 실행에는 거래 해시·주소를 싣지 않는다

## 5. 사용법 (USER_MANUAL 에 더할 것)

### 5.1 화면 `#/sandwich`

사이드바 "샌드위치 탐지" 또는 주소창 `#/sandwich`. 저장된 결과를 보여 줄 뿐 새로 계산하지 않는다.

- 위쪽 숫자 5개: Base 1시간 샌드위치 수(블록당 Wilson 95% 구간), 이더리움 1시간 샌드위치 수, 두 체인의 백런 모양 수, 300개 주소의 검증 거래 중 샌드위치에 속한 수.
- "왜 Base 에서는 0에 가까운가": 앞서 끼어들려면 남의 거래를 미리 봐야 하는데, Base 는 단일 시퀀서·비공개 멤풀이라 볼 수 없다는 설명. 이더리움은 번들과 블록 생산자 직접 지급으로 순서를 산다는 설명과 앞 거래가 피해자보다 싼 수수료 단가를 낸 건수.
- "이더리움 사례 1건": 앞서 사기 → 피해자 거래 → 뒤따라 팔기 3건(단계마다 수수료 단가)과 손익. 손익은 가스 뺀 값과, 공격자 묶음 밖으로 나간 ETH(블록 생산자 지급 추정)까지 뺀 값을 함께 본다. 거래 해시를 누르면 Etherscan.
- "실행별 결과": 블록·스왑 거래·끼어들 기회·샌드위치·순서 섞은 대조 평균·백런·백런 아비트라지.
- 샌드위치 수가 0이라도 "샌드위치가 절대 없다"가 아니라 "이 표본에서 0건, 블록당 상한 몇 %"로 읽는다.

### 5.2 다시 돌리는 법

경로는 레포 루트 기준. 워크트리에서는 `--root /Volumes/CRUCIAL/cts/research/radius-data` 처럼 원래 체크아웃의 `radius-data` 를 준다.

```bash
# 오프라인 재현 (네트워크·키 불필요, 저장된 원문만 읽음)
python3 data-pipeline/sandwich.py --root radius-data --offline
python3 mockup-data/export_sandwich.py --root radius-data
bash deploy/build.sh

# 온라인 수집 (키 필요, 캐시에 없는 것만 요청)
RADIUS_ENV_FILE=/path/to/.env python3 data-pipeline/sandwich.py --root radius-data --workers 2
```

`--only base_1h eth_1h` 처럼 실행 일부만 돌릴 수 있다. 실행이 끝나면 `summary.json` 을 있는 실행 결과로 다시 쓴다.
`sandwich.py` 를 고치면 `mockup-data/sandwich.json` 의 `code_sha256` 이 달라져 `test_sandwich.py` 가 실패한다. 위 오프라인 두 줄로 다시 만든다.
코드를 고치지 않고 `--offline` 만 다시 돌리면 결과 파일의 `generated_at`(따라서 파일 SHA-256)만 바뀐다. `test_equal_to_fresh_export` 는 이 두 필드와 `exported_at` 을 빼고 내용만 비교하므로 실패하지 않는다.

### 5.3 출력 위치

| 파일 | 위치 | 커밋 |
| --- | --- | --- |
| 실행 결과 4개, `summary.json`, `requests_log.jsonl` | `radius-data/sandwich/` | 하지 않음 (전체 주소) |
| 원문 캐시 | `radius-data/sandwich/cache/{base,eth}/responses/` | 하지 않음 |
| 화면 자료 | `mockup-data/sandwich.json` | 함 (주소 가림, Base 해시 없음) |
