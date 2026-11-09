# 직접 근거 검증기 (v6 남은 한계 6번) 적용 기록

2026-11-09. 코드: `data-pipeline/direct_evidence.py`, 연결: `screen_scoring.validated_episodes(review, address, direct)`.
주소는 앞 6자·끝 4자, 거래 해시는 앞 10자·끝 4자만 적는다. 전체 주소·원문은 `radius-data/direct_evidence/` (레포 밖)에 있다.

**이 문서의 숫자는 정답 평가가 아니다.** 확인된 EOA 5개와 무작위 300개 중 일부에 적용해 결과가 상식에 맞는지 본 점검이다.
양성 5개는 담당자 한 분이 준 사례이고, 대조 주소에는 정답 라벨이 없다. 정밀도·재현율을 이 결과로 말하지 않는다.

## 1. 무료 Alchemy 플랜에서 되는 것과 막힌 것 (2026-11-09 직접 호출로 확인)

| 요청 | 결과 | 설계에 준 영향 |
| --- | --- | --- |
| `eth_getTransactionReceipt` | 됨 (`l1Fee` 포함) | 거래 안 모든 이벤트(Transfer·Swap·청산·플래시론)를 여기서 읽는다 |
| `eth_call` 과거 블록 | 됨 | 풀 토큰(token0/1), 직전 블록 slot0·getReserves·fee(), V4 PositionManager.poolKeys, StateView.getSlot0 |
| `eth_getBalance` 과거 블록 | 됨 | 내부 ETH 이동 대신 블록 전후 잔고로 네이티브 ETH를 대사 |
| `alchemy_getAssetTransfers` | 됨 | 컨트랙트 호출 목록·EOA 송신 목록 (toBlock 고정). 표본 1,150건에 실패 거래가 0건이라 실패 거래는 목록에 안 나오는 것으로 보인다(미확인) |
| `trace_transaction`, `debug_traceTransaction` | **막힘** ("not available on the Free tier") | 내부 호출·내부 ETH 이동을 볼 수 없다. 누가 누구를 호출했는지는 로그로만 추정 |
| `eth_getLogs` | **10블록 범위까지만** | 같은 블록 안 앞선 거래의 풀 가격만 확인(1블록 범위). 풀 생성 이벤트 전체 검색은 불가 → V4 풀 키는 poolKeys + 키 해시 대조로 확인 |
| Blockscout API v2 | 이 환경에서는 Cloudflare 차단 | 미식별 이벤트 이름을 외부에서 해석하지 못함 |

요청 1,701건(영수증 1,150 · eth_call 445 · eth_getLogs 42 · 전송 목록 31 · 잔고 20 · 코드 11 · trace 거부 2)을 원문 그대로
`radius-data/direct_evidence/cache/responses/` 에 요청·수집 시각·SHA-256 과 함께 저장했다. URL(키 포함)은 저장하지 않는다.
`--offline` 재실행은 네트워크 없이 같은 결과를 냈다(두 실행 모두 신규 요청 0건, 결과 동일).

## 2. 방법

### 표본

- 고정 종료 블록 53,182,362 (2026-10-28 02:21 UTC, `known_arb5` 원문의 최신 거래). 재실행해도 같은 요청이 된다.
- EOA의 최다 호출 상대(EntryPoint·0 주소 제외)가 코드가 있고 호출의 80% 이상이면(화면의 '한 주소 반복 호출' 기준) **컨트랙트 틀**:
  그 컨트랙트를 호출한 최근 N건(호출자 무관). 같은 컨트랙트를 쓰는 EOA는 한 대상으로 묶는다. 그렇지 않으면 **EOA 틀**: 그 EOA가 보낸 최근 N건.
- N = 양성 200(대상당), 대조 50(주소당). 대조는 최다 상대가 공개 토큰·라우터일 수 있어 모두 EOA 틀로 고정했다(`--eoa-only`).

### 주체

거래를 보낸 EOA + 호출된 컨트랙트 + 아래 둘 중 하나에 해당하는 보조 실행 주소. trace 가 없으므로 로그로만 연결한다.

- 통과형: 스왑의 호출자·수령자 또는 플래시론 차입자 중, 이 거래에서 토큰 순변화가 정확히 0 (WETH 언랩 포함)
- 직접 연결형: 스왑의 호출자(msg.sender)이면서 이 거래 안에서 EOA/컨트랙트와 직접 토큰을 주고받은 주소

### 순환

Receipt 의 Uniswap V2·Aerodrome V2·V3 호환(Uniswap V3, Slipstream)·Pancake V3·Uniswap V4 Swap 을 정규화하고
(V4 는 poolKeys 결과를 keccak 해시해 풀 ID 와 같을 때만 통화 확정), 이벤트 순서와 무관하게 같은 토큰에서 시작해 같은 토큰으로 닫히는 경로(최대 6구간)를 찾는다.
주체의 순변화가 있는 토큰을 시작 토큰으로 고르고, 시장 수가 가장 많은 순환을 대표로 쓴다.

### 7개 근거 (`screen_scoring.GATES`)

| 근거 | met 조건 (원문) | not_met | pending / alternative_observed |
| --- | --- | --- | --- |
| successful_execution | receipt.status = 1 | status = 0 | — |
| distinct_markets | 대표 순환의 시장(풀, V4 는 풀 ID) 2개 이상 | 1개(같은 풀 왕복), 순환 없음 | 해석 못 한 스왑·이벤트가 있어 순환을 배제 못 함 |
| same_asset_quantity | 순환이 닫히고 주체에게 시작 토큰 외 잔여 토큰 0 | 잔여 토큰 있음 | 순환이 주체와 로그로 연결 안 됨, 네이티브 ETH 다리(V4) |
| complete_cash_flow | 주체 관련 Transfer 가 모두 풀 경계(스왑 수량 정확 일치)·V4 정산(토큰별 순액 일치)·플래시론 상환(이벤트 수수료 일치)으로 설명되고, 블록 단위 네이티브 잔고가 정확히 맞음 | (순환 없음) | 설명 안 되는 Transfer(민트·소각·미해석 상대), 잔고 불일치, 같은 블록 다른 거래 미확보 |
| net_profit | 주체의 시작 토큰 순증가 − 가스비 > 0 | ≤ 0 | 자금 흐름이 met 가 아니면 항상 pending. 가스비 = gasUsed×effectiveGasPrice + l1Fee (EOA 지불). WETH 시작이면 1:1, USDC 시작이면 Uniswap V3 WETH/USDC 0.05% 풀(팩토리 getPool 로 신원 확인)의 직전 블록 slot0 한계가격, 그 밖의 토큰은 pending |
| price_gap_source | 거래 직전 각 풀의 한계가격(같은 블록 앞선 거래의 마지막 Swap/Sync, 없으면 직전 블록 상태)에 LP 수수료를 뺀 교환비의 곱 > 1. 2구간은 `criteria_v2.decompose` 로 가격차 비중 계산, ≥ 0.7(THRESHOLDS) | 비중 < 0.7 | 가격 원문 없음(훅 있는 V4 풀, Aerodrome stable 풀, 수수료 판독 실패) |
| alternatives | Receipt 의 모든 이벤트가 전송·승인·스왑·Sync·WETH 래핑 | — | 미식별 이벤트 → pending. 청산(Aave·Compound Comet·Morpho·Compound V2 계열 LiquidateBorrow), 플래시론(Balancer·Morpho·Aave·V3 Flash), 유동성 추가/회수·수수료 청구, 대출·보상 이벤트 → alternative_observed |

각 근거에는 거래 해시·로그 인덱스·원문 응답 파일 위치가 남는다. 확인 못 한 값은 met 로 두지 않는다.

한 거래 안 다리는 같은 시각이라 `decompose` 의 시간 성분이 0이고, 가격차 비중은 사실상 "직전 가격으로 이미 이익 경로였는가(0 또는 1)"를 뜻한다.
3구간 이상 순환은 같은 정의로 교환비 곱 > 1 이면 1, 아니면 0으로 둔다.

### 상태

- 청산 이벤트가 있으면 `liquidation` (아비트라지로 세지 않음)
- 7개 모두 met → `arbitrage_validated`
- 실패 거래, 또는 자금 흐름이 정리된 상태(순환 없음·흐름 판정 완료·주체 Transfer 전부 설명)에서 not_met 이 있으면 `not_arbitrage`
- 나머지는 `hold` (흐름 일부를 설명 못 한 채 나온 not_met 은 그 빈칸 때문일 수 있어 보류)

### 점수 연결

`screen_scoring.validated_episodes(review, address, direct=None)` 는 `direct` (검증기 `results.json`)를 줬을 때만,
그 주소가 보낸 거래 중 7개 근거가 모두 met 이고 근거 위치가 있는 에피소드를 독립 에피소드로 인정한다.
검토 입력만으로는 여전히 승격하지 않고, 독립 해시 2개 이상 + 점수 기준이면 `arbitrage_strong`, 1개 이상이면 `arbitrage_episode` 라는 v6 규칙은 그대로다.
상태와 근거가 어긋나거나 다른 검증기 버전이면 거부한다. `build_screen_report.py --direct-evidence <results.json>` 으로 보고서에 반영한다.
입력이 없으면 기존 300개 결과와 출력은 바뀌지 않는다(재생성한 `review_report.json` 은 생성 시각·코드 해시만 다름).

실제 연결 확인: 4절 대조 실행 결과를 `assemble(..., direct=...)` 에 넣으면 300개 중 `0x87d0…86ee` 하나만 `insufficient` → `arbitrage_episode` 로 바뀐다
(검증 에피소드 2개, 자동화 점수가 기준 미만이라 `arbitrage_strong` 은 아님). 이 활성화 결과는 보고서 산출물(deliverables-v6)에 저장하지 않았다.

## 3. 확인된 EOA 5개 (양성 쪽 상식 점검)

| 대상(표본 틀) | 수집 거래 | 아비트라지 검증 | 청산 | 보류 | 비아비트라지 | 닫힌 순환 | 주요 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `0x16e4…7b19` (컨트랙트, `0xc0ff…9671` 단독 호출) | 200 | 0 | 0 | 162 | 38 | 11 | 유동성 회수로 닫힘 114, 미해석 이벤트 39, 순환 없음 25 |
| `0x583d…9b77` (컨트랙트, 호출 EOA 12개) | 200 | 0 | 7 | 0 | 193 | 5 | 토큰 이동 없음 193, Morpho Liquidate 7 |
| `0xd9ff…76c3` (EOA 틀, 최다 상대 53%) | 200 | 0 | 58 | 61 | 81 | 0 | 미해석·대출 이벤트 116, 토큰 이동 없음 68, 청산 58 |

| 송신 EOA | 거래 | 검증 | 청산 | 보류 | 비아비트라지 | 대표 거래 |
| --- | --- | --- | --- | --- | --- | --- |
| `0xc0ff…9671` | 200 | 0 | 0 | 162 | 38 | 보류 `0x21827a6b…c96f`, 비아비트라지 `0xc2fb2866…4b86` |
| `0xdcd7…d6f1` | 18 | 0 | 0 | 0 | 18 | 비아비트라지 `0x42ca0406…8442` |
| `0x3c29…cba9` | 11 | 0 | 2 | 0 | 9 | 청산 `0x39b6598f…b6d4` |
| `0xd863…0541` | 12 | 0 | 2 | 0 | 10 | 청산 `0x8c32e846…0002` |
| `0xd9ff…76c3` | 200 | 0 | 58 | 61 | 81 | 청산 `0x7d883fb4…6113`, 보류 `0x71f999a1…9e2b` |
| `0x583d…9b77` 의 다른 호출 EOA 9개 | 159 | 0 | 3 | 0 | 156 | 청산 `0x2dd85d82…95ce` |

해석 (확정 아님):

- **청산은 직접 확인됐다.** `0x583d…` 계열 7건은 Morpho Blue `Liquidate`, `0xd9ff…` 58건은 Compound V2 계열 `LiquidateBorrow`(Moonwell 등)와 Aave `LiquidationCall`·Morpho `Liquidate` 이다.
  기존 `analyze_cases.LIQUIDATION_EVENTS` 에는 Compound V2 계열이 없어 이번에 검증기 쪽에 추가했다(없었다면 58건 중 대부분이 보류로 남았다).
- `0x583d…` 의 나머지 193건은 성공했지만 토큰 이동이 전혀 없고 미식별 이벤트 4개만 남는 거래다. 기회를 확인만 하고 실행하지 않는 호출로 보이지만 이벤트 이름을 확인하지 못했다.
  최근 200건을 보낸 EOA 12개 중 담당자가 준 3개는 41건이고, 나머지 9개도 같은 컨트랙트를 쓴다(같은 운영자일 가능성; 미확인).
- `0x16e4…` 는 200건 중 156건에 플래시론(Balancer·Morpho)이 있고, 114건은 "WETH → 토큰 → V4 → LP 지분형 토큰 → 소각 → V3 포지션 회수(Burn/Collect)로 WETH 회수" 구조다.
  스왑만으로는 순환이 닫히지 않고 유동성 회수 다리로 닫혀, 현재 정의(여러 시장 스왑 순환)로는 판정할 수 없어 보류다. 이 봇의 주력은 이 유형으로 보인다.
- `0x16e4…` 에서 순환이 잡힌 11건 중 자금 흐름(블록 잔고 포함)이 완전히 맞은 1건(`0xc2fb2866…4b86`, 2풀 순환)은
  총이익 410,127,913,873 wei < 가스비 4,881,195,047,001 wei 로 순손실이라 not_arbitrage.
  1건(`0x942d474d…dd67`)은 Transfer 는 모두 설명되지만 주체가 USDC 5,169 단위를 내준 채 끝나(재고 사용) not_arbitrage.
  나머지 9건은 실행 주소 `0x2c64…3a49` 의 잔액 변동, LP 회수 흐름, 주체와 로그로 연결되지 않는 실행 주소 등 설명 안 되는 부분이 있어 보류다.
- 결론: 양성 5개 EOA의 표본 600건에서 **아비트라지 검증 0건, 청산 65건**. 이 봇들이 "청산과 아비트라지를 함께 한다"는 설명 중 청산은 원문으로 확인했고,
  아비트라지 쪽은 현재 정의가 다루지 못하는 유형(LP 지분 회수형, 플래시론 동반)이 대부분이라 판정을 보류했다. 0건은 "아비트라지가 아니다"가 아니다.

## 4. 대조: 무작위 300개 중 11개 (주소당 최근 50건)

| 주소 (EOA 틀) | 집단 | 거래 | 검증 | 청산 | 보류 | 비아비트라지 | 닫힌 순환 | 주요 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `0x6fec…af40` | 자동화·번들러(EntryPoint v0.6) | 50 | 0 | 0 | 50 | 0 | 1 | 미해석 이벤트(UserOperation 등) 49 |
| `0x705f…8eed` | 자동화·번들러(v0.6) | 50 | 0 | 0 | 50 | 0 | 1 | 미해석 이벤트 49 |
| `0x4337…abf5` | 자동화·번들러(v0.7) | 50 | 0 | 0 | 35 | 15 | 0 | 미해석 이벤트 35, 토큰 이동 없음 15 |
| `0x5055…f639` | 자동화·거래소 중계형 | 50 | 0 | 0 | 0 | 50 | 0 | 스왑 없음 50 |
| `0x2cd7…e2fb` | 자동화·거래소 중계형 | 50 | 0 | 0 | 0 | 50 | 0 | 순환 없음 46 |
| `0xca83…4018` | 사람에 가까움 | 50 | 0 | 0 | 50 | 0 | 0 | 미해석 이벤트 50 |
| `0x87d0…86ee` | 사람에 가까움 | 50 | **2** | 0 | 12 | 36 | 14 | 토큰 이동 없음 36, 흐름 미설명 12 |
| `0x4c15…d7fa` | 사람에 가까움 | 50 | 0 | 0 | 50 | 0 | 0 | 미해석 이벤트 50 |
| `0xaa2a…0657` | v6 같은 토큰 순증가 신호 | 50 | 0 | 0 | 2 | 48 | 0 | 토큰 이동 없음 39 |
| `0x07ae…0e67` | v6 같은 토큰 순증가 신호 | 50 | 0 | 0 | 50 | 0 | 0 | 미해석 이벤트 50 |
| `0xe6e0…cd67` | v6 같은 토큰 순증가 신호 | 50 | 0 | 0 | 28 | 22 | 0 | 미해석 이벤트 28 |

- 번들러·거래소 중계형 250건에서 아비트라지 검증 0건이다. 예상대로다. 다만 번들러는 대부분 미해석 이벤트 때문에 "보류"이며, "아님"으로 확정된 것은 아니다.
- **이상 결과: '사람에 가까움' 대조 `0x87d0…86ee` 에서 2건이 검증됐다.** 원인을 원문으로 확인했다.
  - 이 주소는 송신의 43%를 컨트랙트 `0x4917…54f9` 로 보내고, 최근 50건 중 36건은 토큰 이동 없는 성공 거래, 14건은 USDC·WETH 에서 시작해 두 풀을 돌아오는 순환이다.
  - 검증된 `0x95fd874a…c70a`: WETH → 토큰(V3 풀) → WETH(다른 V3 풀), 총이익 26,820,390,419,553 wei − 가스 10,669,036,884,561 wei > 0, 직전 가격 교환비 곱 1.00082, 블록 잔고 정확히 일치, 다른 이벤트 없음.
  - 검증된 `0x81bf6ad6…306f`: USDC → 토큰 → USDC, 총이익 36,004 (USDC 최소단위) − 가스 환산 약 14,605 > 0, 교환비 곱 1.00018.
  - 나머지 12건 순환은 훅 있는 V4 풀(정산 순액 불일치, 가격 미지원)과 Aerodrome stable 풀 때문에 보류.
  - 즉 검증기의 오탐이라기보다 **v6 화면 규칙이 이 주소를 '사람에 가까움'으로 잘못 둔 것**으로 보인다(전송 이력만 보면 컨트랙트 안 순환이 안 보인다). 이 판단도 정답 라벨은 아니며 담당자 확인이 필요하다.
- v6 의 "같은 토큰 순증가" 신호 주소 3개는 검증 0건이다. `0xe6e0…` (순증가 136건)은 미해석 이벤트가 많아 보류가 대부분이다.

## 5. 한계

- trace 가 없어 내부 호출을 보지 못한다. 보조 실행 주소는 로그로만 연결하며, 공개 라우터를 실행 주소로 묶을 수 있다(순변화 0이면 결과에 영향 없음).
- 네이티브 ETH 는 블록 전후 잔고로만 대사한다. 같은 블록의 다른 거래·외부 유입을 모두 모으지 못하면 pending 이다(보수적). 정확히 맞는 경우에도 우연 일치를 배제하는 증명은 아니다.
- 해석하는 시장: Uniswap V2·Aerodrome V2(volatile 만 가격)·V3 호환·Pancake V3·Uniswap V4(훅 없는 풀만 가격). Curve·Balancer 스왑·Fluid·훅 V4·LP 지분 회수는 보류로 남는다.
- 가격차는 한계가격 기준이다. 거래 규모 영향은 실행 성분으로 빠지고, 2풀 이상 순환의 가격차 비중은 0/1 이다. V2 수수료는 해당 스왑 수량과 직전 잔고에서 역산한다.
- 미식별 이벤트는 대안 설명을 배제하지 못해 pending 이다. 그래서 번들러·일반 사용자 거래 대부분이 "보류"로 남는다(보류 ≠ 아비트라지).
- 실패 거래가 전송 목록에 나오지 않는 것으로 보여 표본이 성공 거래 위주다.
- 표본은 최근 200/50건이고 2026-10-28 이전 수 시간~수 일 구간이다. 기간·봇 운영 변화에 따라 달라질 수 있다.
- 기준값(가격차 비중 0.7)은 v2 탐색값 그대로다.

## 6. 다음 단계 (정답셋)

1. 담당자에게 `0x87d0…86ee` 와 `0x4917…54f9` 가 아비트라지 봇인지, `0x583d…` 의 무이동 호출과 다른 호출 EOA 9개가 같은 운영자인지 확인 요청.
2. `0x16e4…` 의 LP 지분 회수형(소각 → V3 Burn/Collect)을 별도 유형으로 정의할지 결정. 정의하면 회수 다리를 순환에 넣고 지분 토큰의 회수 가치를 가격 근거로 쓴다.
3. 플래시론 동반 거래를 '대안 정황'으로 둘지(현재), 수수료까지 상환이 맞으면 '자금 조달'로 볼지 결정. 현재 표본에서는 플래시론 때문에만 막힌 거래는 0건이다.
4. 거래 단위 라벨(검증·청산·보류·아님)을 담당자 확인으로 모은 뒤, 학습/검증 분할은 운영자(공유 컨트랙트) 단위로 나눈다.

## 재현

```bash
# 대상 계획 (EOA → 최다 호출 컨트랙트), 수집, 판정. 키는 RADIUS_ENV_FILE 또는 레포 루트 .env
RADIUS_ENV_FILE=<원래 체크아웃>/.env python3 data-pipeline/direct_evidence.py --plan radius-data/known_arb5/addresses.txt \
  --raw-dir radius-data/known_arb5/raw --group known_positive \
  --targets radius-data/direct_evidence/targets_known_arb5.json --out radius-data/direct_evidence/known_arb5
RADIUS_ENV_FILE=... python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_known_arb5.json \
  --out radius-data/direct_evidence/known_arb5 --n 200
# 대조: --plan <주소 파일> --raw-dir radius-data/random300/review-v3/raw --group <이름> --eoa-only, 실행은 --n 50
# 원문만으로 재계산 (네트워크·키 불필요)
python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_known_arb5.json \
  --out radius-data/direct_evidence/known_arb5 --n 200 --offline
```

출력: `<out>/results.json` (전체 주소, 레포 밖), `<out>/masked-summary.md` (가린 표).
