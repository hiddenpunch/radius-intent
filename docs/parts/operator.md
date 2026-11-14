# 상세 명세 (갈래): 운영 주체 관계 그래프와 행동 패턴

통합 단계에서 `docs/SPEC.md`(2.16·2.17절, 3.6절, 4.7·4.8절)와 `docs/USER_MANUAL.md` 에 합칠 내용이다. 형식은 SPEC 과 같다.
주소와 거래 해시는 `0x1234…abcd` 처럼 앞뒤만 적는다. 결과 보고서는 `data-pipeline/reports/OPERATOR_PATTERNS.md`.

## 용어 (SPEC 용어 표에 더할 것)

| 용어 | 뜻 |
| --- | --- |
| 확인 간선 (confirmed) | 온체인 거래·호출 결과로 직접 확인한 관계. `calls`·`transfer`·`gas_funding`·`owner`·`hardcoded` 에는 거래 해시나 원문 응답 파일과 SHA-256 이 붙는다. `uses_pool` 은 영수증 응답 위치와 거래 해시만, `pool_token` 은 검증기 결과의 스왑 다리에서 센 것이라 거래 해시·SHA-256 이 없다 |
| 추정 간선 (inferred) | 같은 컨트랙트를 주로 호출, 같은 첫 ETH 자금원처럼 추정한 관계. 운영 주체 후보 묶음에 쓰지 않는다 |
| 운영 주체 후보 (OP-###) | 확인 간선에 규칙 K1~K3 만 적용해 이은 주소 묶음. 같은 운영자로 확인했다는 뜻이 아니다 |
| 봇 후보 컨트랙트 | 분석한 EOA 가 송신 20건 이상 중 80% 이상 호출하는, 코드 있는 주소(공개 상수·토큰 제외) |
| 이상 점수 | 지표 12개의 robust z 중 가장 큰 \|z\| 3개의 평균. 무작위 300개 기준으로 드문 정도이며 위험 판정이 아니다 |
| 화면에서 뺀 묶음 (withheld) | 가린 주소와 전체 주소가 함께 든 운영 주체 후보·추정 묶음. 전체 주소의 이력에서 가린 주소를 되찾을 수 있어 화면 데이터에 싣지 않고 개수만 남긴다 |

## 1. 흐름

```
radius-data 원문 + 검증기 v2 결과 + RPC 캐시 -> operator_graph.py -> graph.json (+ 가린 operator_graph.json)
                                                       └-> patterns.py -> patterns.json (+ 가린 patterns.json) -> 화면 #/operators, 주소 상세 '행동 패턴'
```

| 단계 | 입력 | 처리 | 출력 | 파일 |
| --- | --- | --- | --- | --- |
| 1. 그래프 | 주소 목록 5종, 전송 이력 원문, 검증기 v2 `results.json`, RPC(코드·owner·첫 자금) | 이력 요약 → 코드 확인 → 봇 후보 → owner() → 첫 ETH → owner→호출 EOA ETH → 그래프·묶음·추정 관계 | `radius-data/operator/graph.json`, `requests_log.json`, `cache/`, (선택) `mockup-data/operator_graph.json` | `data-pipeline/operator_graph.py` |
| 2. 패턴 | 같은 이력·검증기 결과, `graph.json` 의 `private`·`sets` | 주소별 지표 12개, 흐름 모양, 경로 재사용, robust z·이상 점수 | `radius-data/operator/patterns.json`, (선택) `mockup-data/patterns.json` | `data-pipeline/patterns.py` |
| 3. 화면 | 위 두 공개 JSON | `build_mockup.py` 가 `operatorGraph`, `patterns` 로 싣는다 | `#/operators`, 주소 상세 구역 | `mockup-data/app/js/74-operators.js` |

## 2. 모듈별 명세

### 2.16 `data-pipeline/operator_graph.py` (버전 `operator-graph-v1`)

원문 접근(캐시):

| 함수·클래스 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `throttled_transport(key, min_interval=0.25, retries=8, sleep, opener, clock)` | API 키 | 전송 함수 (`.state{http, retried}`) | Alchemy Base 메인넷. 간격 0.25초. 429·5xx 는 min(2^k, 30)초 기다려 재시도, 끝까지 실패하면 `RuntimeError`(캐시에 남기지 않음). 그 밖의 HTTP 거절은 오류 본문으로 돌려줘 캐시에 남김. URL·키는 어디에도 남기지 않음 |
| `ChainSource(shared_dirs, own_dir, transport=None, offline=False)` | 기존 캐시 폴더 목록(읽기 전용), 이 갈래 캐시 | 객체 | 기존 캐시에 같은 요청이 있으면 그것을, 없으면 `direct_evidence.Source`(이 갈래 캐시)로. `transport` 가 없으면 오프라인 |
| `ChainSource.call(method, params)`, `.ref(method, params)` | | 결과 / `{cache, method, response, sha256}` | `by_method`(새 요청 메서드별), `hits`(캐시별 조회 수), `requests`(새 요청 수) |
| `transfer_params(direction, address, to_block, page_key=None, categories=("external","erc20"))` | | 요청 인자 | 1쪽 1,000건, 최신순, 고정 `toBlock` |
| `collect_history(src, address, to_block, more_pages=5)` | | 원문 dict(`out`, `in`, `truncated`, `pages`, `responses`) | `screen_addresses.fetch` 와 같은 방식(첫 쪽 + 짧게 끝난 쪽만 최대 5쪽). 잔고 보충은 안 함 |
| `first_funding(src, address, to_block)` | | `{funder, tx_hash, block, timestamp, value_wei, source}` 또는 None | `toAddress`, external, 값 > 0, 오래된 순 1건, `fromBlock 0x0`. 최소 금액 기준이 없어 먼지 송금(10^12 wei 미만, 이번 데이터 297개 중 16개)도 첫 자금원이 된다 |
| `direct_eth(src, sender, recipient, to_block)` | | 같은 모양 또는 None | `sender → recipient` ETH 외부 거래 중 가장 이른 1건 |
| `read_owner(src, contract, to_block)` | | (owner 또는 None, 상태, 원문 위치) | `eth_call owner()`(`0x8da5cb5b`). 상태 `ok`, `zero_owner`, `not_an_address`(32바이트 주소 아님), `reverted_or_error:<코드>` |

이력 요약과 그래프(네트워크 없음):

| 함수·클래스 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `transfers(raw)` | 이력 원문 | 행 목록 | `uniqueId` 로 out/in 중복(자기 송금) 제거, 블록 순 |
| `address_view(address, raw, source=None)` | | 요약 dict | `calls`(외부 송신 해시별 받는 쪽 수), `sends`(전체 송신), `counted_sends`(0 주소 제외), `top_peer`·`top_share`(EntryPoint 제외), `funds{(보낸, 받은, 자산): {n, raw_total, tx}}`(값 > 0), `hours`(UTC 송신 분포), `tokens` |
| `repeat_contracts(view, share=0.8, min_sends=20)` | | 주소 목록 | 한 상대 반복 조건을 맞는 최다 상대 |
| `code_kind(code)` | | `eoa`/`contract` | `0x` 와 EIP-7702 위임(`0xef0100…`)은 EOA |
| `Graph.node(address, kind=None, **attrs)`, `Graph.edge(kind, src, dst, level=None, **attrs)` | | | 간선 id `e1`…, 근거 수준 기본값은 `EDGE_KINDS` |
| `cluster_links(edges)` | 간선 목록 | (규칙, a, b, 간선 id) 목록 | **확인 간선만** 본다. 아래 규칙 표 |
| `clusters(edges, members_of_interest)` | | 묶음 목록 `{id, members, links, rules}` | `UnionFind` 로 이은 연결 요소 중 분석 주소가 있고 2개 이상. 크기 내림차순으로 `OP-001`… |
| `hour_similarity(a, b)` | 24칸 분포 2개 | 코사인 또는 None | 시간 패턴(추정 속성) |
| `hour_baseline(views, addresses, groups_by_addr=None, threshold=0.98)` | 주소 요약, 기준 주소(무작위 300개), 주소 → 주소 검사 단계 | `{threshold, addresses, pairs{all, <단계>: {pairs, high, share}}}` | 기준 주소 쌍 중 시간대 유사도가 `threshold` 이상인 비율. 같은 단계끼리도 센다(아비트라지 두 단계는 합침). 추정 묶음의 유사도를 읽는 기준값 |
| `inferred_groups(views, funding, bot_contracts, funder_kind)` | | 추정 묶음 목록 | `shared_contract`(같은 봇 후보 컨트랙트를 2개 이상이 주로 호출, `hour_similarity{min, median, max}`, `calls`), `same_funder`(첫 ETH 자금원이 같은 2개 이상, `common_funder` = 10개 이상) |
| `build(views, sets, codes, owners, funding, owner_eth, episodes_by_set, bot_contracts, token_set)` | 요약 입력 | (Graph, 묶음, 추정 묶음) | 호출 간선은 코드를 확인한 컨트랙트만(`share` = 0 주소를 뺀 송신 중 비중, `share_all` = 전체 송신 중 비중). 두 분석 주소 사이 이동은 한 번만. 첫 자금 거래와 같은 owner→EOA 이동은 `gas_funding` 하나로. 풀 사용·풀 토큰은 `unique_episodes` 로 겹친 에피소드를 한 번만 센다. 추정 묶음이 30개 이하면 쌍 간선도 만든다 |

입력과 출력:

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `find_data(start)` | | 경로 | 상위 폴더에서 `radius-data` 를 찾음 |
| `load_sets(data)`, `load_results(data)`, `other_callers(results, sets)` | | | 주소 목록 4종, 검증기 v2 결과 3개, 기업 제공 봇의 컨트랙트 틀 표본에 보인 다른 송신 EOA |
| `unique_episodes(lists)` | 에피소드 목록 여러 개 | 에피소드(생성기) | (EOA 소문자, `tx_hash`)가 같으면 먼저 나온 것 하나만. 대조군·v6_gain_signal 11개 주소는 random300_v2 와 controls_v2 에 같은 거래가 50건씩 있다(상태·스왑 같음, `target_group` 만 다름) |
| `histories(data, sets, extra, src, to_block)` | | 주소 → (원문 경로 또는 dict, 출처) | 300개 = `random300/review-v3/raw`, 기업 제공 = `known_arb5/raw`(파일 SHA-256), 그 밖 = `collect_history` |
| `collect(data, src, to_block)` | | `build` 입력 dict | 코드 확인 대상 = 주소마다 호출 상위 3곳 + 검증기 호출 컨트랙트 + 자금원·owner |
| `private_set(inp, graph)` | | 주소 집합 | 기업 제공 5개, 대조군, 다른 송신 EOA, 그들의 호출·자금 상대(공개 상수·토큰 제외), 그들의 첫 자금원, 검증기 틀·주체·보조 주소, 그 컨트랙트들의 owner |
| `group_of(sets)`, `open_addresses(sets)` | | | 대표 집단(대조군 우선), 전체 주소로 보여도 되는 주소 = 300개 - 기업 제공 - 대조군 |
| `display(address, private, open_set)`, `display_tx(h, private_edge)`, `mask(a)` | | 문자열 | 비공개면 앞 6자…끝 4자, 비공개 간선의 해시는 앞 10자…끝 4자 |
| `leak_check(text, private)` | 공개 JSON 문자열 | 없음 또는 `ValueError` | 비공개 주소의 40자리(0x 유무·대소문자 무관)가 있으면 오류 |
| `full_result(inp, graph, cl, groups, meta)`, `public_export(full, private)`, `known_case(full, withheld_groups=())` | | dict | 4.7절. `public_export` 는 가린 주소와 전체 주소가 함께 든 묶음을 빼고(`withheld`), 사례 컨트랙트를 300개 주소도 호출하면 `ValueError`(공개 범위 검토 필요), 끝에 `leak_check`. `known_case` 는 시각을 날짜까지만, 첫 ETH 자금원을 이름(`자금원 1`…)으로 싣고, 행마다 같은 컨트랙트 추정 묶음에 들었는지(`in_shared`)를 붙인다 |
| `main()` | 아래 CLI | 파일 | |

CLI: `operator_graph.py [--data DIR] [--out DIR] [--to-block N] [--offline] [--public PATH] [--screen PATH]`. `--screen`(기본 `mockup-data/screen_review.json`)은 시간대 유사도 기준값을 단계별로 나눌 때만 쓴다. 기본 `--out <data>/operator`, `--to-block 0x32B7F9A`(검증기와 같음). 온라인 실행은 `RADIUS_ENV_FILE`(또는 저장소 루트 `.env`)의 `ALCHEMY_API_KEY` 를 쓰고 `requests_log.json` 에 실행별 요청 수를 쌓는다.

운영 주체 후보 규칙 (`CLUSTER_RULES`, 확인 간선만):

| 규칙 | 잇는 것 | 필요한 간선 |
| --- | --- | --- |
| `K1_owner` | owner ↔ 컨트랙트 | `owner` |
| `K2_hardcoded_caller` | EOA ↔ 컨트랙트 | `calls`(EOA→컨트랙트) + `hardcoded`(컨트랙트 코드에 EOA 20바이트, 바이트 경계) |
| `K3_funded_by_owner` | EOA ↔ 컨트랙트 | `calls` + `owner`(owner ≠ EOA) + owner→EOA ETH(`transfer` 또는 `gas_funding`) |

`owner` 는 고정 종료 블록에서 읽은 값이라 호출 당시의 owner 와 다를 수 있다. K3 는 여러 사용자에게 ETH 를 보내는 서비스의 owner 를 따로 거르지 않는다(지금 묶음은 작아서 그런 오탐은 관찰되지 않았다).

### 2.17 `data-pipeline/patterns.py` (버전 `patterns-v1`)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `common_start(raw)` | 이력 원문 | 시각 또는 None | `screen_addresses.common_start` 와 같음. 이 시각 이후(엄격히)만 쓴다 |
| `hhi(counter)`, `entropy_evenness(hours)` | | 0~1 또는 None | 상대별 건수 HHI, 24칸 정규화 엔트로피 |
| `path_stats(episodes)` | 한 EOA 의 검증기 에피소드 | `{episodes, with_path, distinct, reuse, top_path, top_count, top_share, status}` | 경로 = 스왑(+Vault 스왑)의 `market` 을 로그 순서대로. 재사용 = 1 - 서로 다른 경로 / 경로 있는 에피소드 |
| `flow_shape(fan_in, fan_out, out_top_share, out_moves)` | | `sink`/`collect`/`distribute`/`mixed` | 위에서부터: 송신 이동 5건 이상이고 80% 이상이 한 곳 / 받은 상대 10곳 이상이고 보낸 상대의 5배 이상 / 그 반대 / 그 밖. 공용 상대(풀·에어드롭)를 거르지 않아 `collect` 가 자금 집결을 뜻하지 않을 수 있다 |
| `features(address, raw, episodes)` | | 행 dict | 지표 12개(`FEATURES`), `flow`, `path`, `window`, `span_days`(최소 1시간) |
| `transform(name, value)` | | 수 | 비율 지표는 그대로, 건수 지표는 log10(1+x) |
| `reference(rows)` | 기준 집단 행 | 지표별 `{n, median, mad, meanad}` | 값 없는 지표(경로 없음 등)는 뺀다 |
| `robust_z(x, stat)` | | z 또는 None | (x - 중앙값) / max(1.4826·MAD, 1.2533·평균 절대 편차). 둘 다 0 이면 같으면 0, 다르면 ±10. \|z\| 상한 10 |
| `score(row, ref)` | | (z dict, 점수, 이유 3개) | 이유 = \|z\| 큰 순 3개 `[지표, z]` |
| `analyse(rows_by_set, reference_set="random300")` | 집단별 행 | 기준 통계 | 모든 행에 `z`, `score`, `reasons`, `flagged`(점수 ≥ 3.5), `percentile`(기준 점수 중 낮은 비율), 기준 집단에만 `rank` |
| `summary(rows_by_set, ref)` | | 집단별 요약 | `n`, `flagged`, `score_median`, `flow`, `with_path`, `path_reuse_median`, `reasons` |
| `collect(data)` | | 집단별 행 | 대조군·다른 송신 EOA 이력은 그래프 단계 캐시를 오프라인으로 읽는다. 에피소드는 `og.unique_episodes` 로 한 번만 센다 |
| `public_export(rows_by_set, ref, summ, private, meta, screen_groups=None, open_set=None)` | | dict | 4.8절. 가린 주소 행은 `window` 를 싣지 않는다(초 단위 시각 → 블록 → 주소 복원 방지). 끝에 `leak_check` |
| `main()` | `--data`, `--graph`(기본 `<data>/operator/graph.json`), `--out`(기본 `<data>/operator/patterns.json`), `--public`, `--screen`(기본 `mockup-data/screen_review.json`, 단계 대조용) | 파일 | 네트워크 없음 |

### 2.18 화면 `mockup-data/app/js/74-operators.js` (`#/operators`)

| 함수 | 설명 |
| --- | --- |
| `renderOperators()` | 읽는 법, 숫자 5개(화면에서 뺀 묶음 수 포함), 기업 제공 봇 사례, 운영 주체 후보(규칙 표 + 묶음별 간선·근거), 추정 관계(두 종류 표, 8개 넘으면 접음), 패턴 지표, 이상 점수 상위 15개, 기업 제공·대조군 위치, 한계, 출처 |
| `opCaseHtml(c)`, `opCaseSvg(c)`, `opHourBase(c)` | 같은 컨트랙트를 호출한 EOA 와 첫 ETH 자금원(이름만) 그림·표. 실선 = 확인, 주황 점선 테두리 = 추정. 송신 비중은 0 주소 제외와 전체 송신 기준을 함께, 시간대 유사도는 무작위 300개 쌍 기준값과 함께 적는다 |
| `opPatternSection(addr)` | 주소 상세(`67-screen.js renderScreenAddr`, 저장된 300개만)의 "행동 패턴" 구역. 대조군 8개는 가린 주소 키로 찾는다 |
| `opAddr(id)`, `opTx(h)`, `opLevel(level)`, `opVal(name, v)`, `opReasons(r)` | 가린 주소는 링크 없음, 300개 주소는 `#/screen/<주소>`, 근거 수준 표시, 지표 값 표시 |

공유 파일 변경: `00-core.js` 사이드바 한 줄, `10-router.js` 경로 한 줄, `67-screen.js` 주소 상세 한 줄, `build_mockup.py` 기존 줄은 고치지 않고 블록 하나를 더해 `operatorGraph`, `patterns` 를 싣는다(앱 템플릿일 때만). 전역 이름은 `OP_GRAPH`, `OP_PAT` 처럼 `OP_` 접두어를 쓴다. 기존 `70-graph.js` 의 `GraphView` 는 프로필 데이터와 노드 종류(거래소·브리지·위장 주소)에 맞춘 것이라 확인/추정 수준을 나눠 그리는 사례 그림에는 쓰지 않았다. 테스트 `mockup-data/test_operators.js`.

## 3. 파라미터 표 (3.6절)

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| 고정 종료 블록 | 53,182,362 | 블록 | `operator_graph.DEFAULT_TO_BLOCK` | 검증기와 같은 값 |
| 요청 간격 | 0.25 | 초 | `throttled_transport` | 다른 갈래와 키를 같이 써서 초당 5건 이하로. 탐색값 |
| 재시도 | 8회, 대기 min(2^k, 30) | 회, 초 | 같은 곳 | 1차 실행에서 6회·2^k 로 429 를 다 써서 늘림. 탐색값 |
| 봇 후보 · 한 상대 반복 | 송신 ≥ 20, 비중 ≥ 0.8 | 건, 비율 | `REPEAT_MIN_SENDS`, `REPEAT_SHARE` | 주소 선별의 한 상대 반복과 같은 값 |
| 코드 확인 상대 수 | 3 | 곳/주소 | `TOP_PEERS` | 요청량 제한. 탐색값 |
| 공용 자금원 표시 | 10 | 주소 | `COMMON_FUNDER` | 탐색값, 근거 없음 |
| 쌍 간선 상한 | 30 | 주소 | `PAIR_LIMIT` | 출력 크기 제한 |
| 간선 거래 예시 | 3 | 건 | `SAMPLE_TX` | 출력 크기 제한 |
| \|z\| 상한 | 10 | | `patterns.CAP` | 한 지표가 점수를 독점하지 않게. 탐색값 |
| 이유 지표 수 | 3 | 개 | `TOP_REASONS` | 탐색값 |
| 이상 표시 | 3.5 | 점수 | `FLAG_SCORE` | 탐색값. 지표 하나의 수정 z 에 쓰는 관례값(Iglewicz & Hoaglin 1993)을 빌려 왔지만, 이 점수는 \|z\| 상위 3개의 평균이고 흩어짐도 max(MAD, 평균 절대 편차) 기반이라 그 근거가 그대로 맞지는 않는다. 보정 안 함 |
| 시간대 유사도 기준 경계 | 0.98 | 코사인 | `HOUR_SIM_HIGH` | 기업 제공 봇 사례의 최솟값(0.98) 근처. 탐색값 |
| 흐름 모양 | 상대 10곳, 5배, 한 곳 80%, 송신 이동 5건 | | `FLOW_MIN`, `FLOW_RATIO`, `SINK_SHARE`, `SINK_MIN` | 탐색값, 근거 없음 |
| 상위 목록 | 15 | 주소 | `TOP_LIST` | 화면 크기 |

## 4. 데이터 형식

### 4.7 `operator_graph.json` (화면 `#/operators`)

| 키 | 내용 |
| --- | --- |
| `version`, `meta` | `generated_at`, `to_block`, `offline`, `code_sha256`, `requests`(이번 실행), `collection_runs`·`collection_requests`(온라인 실행 기록 합), `parameters`, `scope` |
| `node_kinds`, `edge_counts` | 종류별 노드 수, `종류:수준` 별 간선 수 |
| `rules`, `edge_kinds` | 규칙 설명, 간선 종류별 `{level, text}` |
| `sets` | 집단별 주소 수 |
| `bot_contracts`, `owners`, `funding` | 봇 후보 수, owner() 상태별 수, 첫 자금원 `{found, total}` |
| `clusters[]` | `id`, `rules`, `members[]{id, masked, kind, group, code_bytes, public_name}`, `links[]{rule, a, b, edges}`, `edges[]{id, kind, level, src, dst, count, share, asset, tx, source_sha256, hour_similarity}` |
| `inferred[]` | `kind`, `via`(노드), `size`, `members[]`, `hour_similarity`, `calls`, `common_funder`, `funder_kind`, `pairs_omitted` |
| `case` | 기업 제공 봇이 가장 많이 함께 호출한 컨트랙트: `contract`, `code_bytes`, `owner_status`, `owner`, `owner_is_caller`, `callers[]{id, group, calls, share, share_all, first_funder, funder_is_owner, funded_on, in_shared}`, `cluster`, `inferred[]{kind, size, hour_similarity, withheld}`, `hour_baseline`. 주소는 모두 가림. `first_funder` 는 이름(`자금원 1`…, 표의 송신 EOA 이면 그 가린 주소), `funded_on` 은 날짜(YYYY-MM-DD)만 |
| `withheld` | `{clusters, inferred{종류: 수}, rule}` 화면에서 뺀 묶음 수 |

레포 밖 `graph.json` 은 같은 키에 전체 `nodes`, `edges`, `funding`, `owners`, `private`(비공개 주소 목록)를 더 갖는다.

### 4.8 `patterns.json` (화면 `#/operators`, 주소 상세)

| 키 | 내용 |
| --- | --- |
| `meta` | `generated_at`, `graph_generated_at`, `reference_set`, `code_sha256`, `parameters`, `scope` |
| `features[]` | `name`, `ko`, `transform`, `text` |
| `reference` | 지표별 `{n, median, mad, meanad}` (변환 후) |
| `summary` | 집단별 2.17 `summary` |
| `top` | 이상 점수 상위 15개 주소 키 |
| `addresses` | 300개 주소(대조군 8개는 가린 키) → `id`, `group`, `score`, `rank`, `percentile`, `flagged`, `reasons`, `f`(지표 값), `z`, `span_days`, `out_tx`, `window`(가린 키 행은 null), `flow{shape, out_moves, in_moves, out_top, out_top_share, in_top, in_top_share}`, `path{…, top_path}`, `top_call` |
| `others[]` | 기업 제공·대조군·다른 송신 EOA: 같은 키에서 상대 주소·경로를 빼고 `window` 는 null |
| `stage_vs_flag` | 이상 표시 여부 × 주소 검사 단계 건수 |

## 5. 사용법 (USER_MANUAL 에 더할 것)

- 화면: 사이드바 "운영 주체 · 행동 패턴" 또는 `#/operators`. "확인" 표시는 거래·호출 결과로 직접 확인한 관계, "추정" 표시는 묶음에 쓰지 않은 관계다. 주소 검사 결과(`#/screen/<주소>`) 아래쪽 "행동 패턴" 구역에서 그 주소의 이상 점수와 이유, 흐름 모양, 반복 경로, 속한 묶음을 본다.
- 공개 범위: 기업 제공 주소와 그 주소로만 알게 된 주소는 가려서 보이고, 가린 주소와 전체 주소가 함께 든 묶음은 목록에서 빠진다(빠진 개수는 숫자 칸과 구역 제목에 나온다). 가린 주소 옆에는 초 단위 시각을 싣지 않는다.
- 다시 만들기(네트워크 없음):

```
python3 data-pipeline/operator_graph.py --data ../radius-data --offline --public mockup-data/operator_graph.json
python3 data-pipeline/patterns.py --data ../radius-data --public mockup-data/patterns.json
bash deploy/build.sh
```

- 새로 수집: `--offline` 을 빼고 `RADIUS_ENV_FILE=<.env 경로>` 를 준다. 새 응답은 `radius-data/operator/cache` 에만 쓰고, 기존 `direct_evidence/cache` 는 읽기만 한다.
- 테스트: `cd data-pipeline && python3 -m pytest -q test_operator_graph.py test_patterns.py`, `node mockup-data/test_operators.js`.
