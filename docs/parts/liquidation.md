# 청산 판정기 명세 (`liquidation-v1`)

이 문서는 SPEC.md 에 합칠 부분 명세다. SPEC.md 와 같은 방식으로, 코드를 옮겨 붙이지 않고 각 단계가 무엇을 받아 무엇을 내는지와 판정에 쓰는 값을 적는다.
주소와 거래 해시는 `0x1234…abcd` 처럼 앞뒤만 적는다. 코드에 상수로 들어 있는 프로토콜 컨트랙트(Morpho Blue 등)는 그대로 적는다.
적용 결과와 숫자는 `data-pipeline/reports/LIQUIDATION.md` 에 있다.

## 용어

| 용어 | 뜻 |
| --- | --- |
| 청산 | 담보 가치가 부족해진 차입자의 부채를 제3자(청산자)가 대신 갚고, 그 대가로 담보를 할인된 값에 받는 거래 |
| 청산자 | 청산 이벤트에 적힌 `liquidator`(Aave·Compound V2) 또는 `caller`(Morpho Blue). 보통 봇 컨트랙트다 |
| 청산 보너스 | 받은 담보의 가치 − 갚은 부채의 가치. 두 쪽 모두 그 프로토콜의 오라클 가격(거래 직전 블록)으로 ETH 환산 |
| 상환 다리·압류 다리 | 청산자가 부채 토큰을 프로토콜에 보낸 Transfer, 프로토콜이 담보 토큰을 청산자에게 보낸 Transfer |
| 청산 판정기 | 청산 이벤트가 있는 거래 1건의 영수증 원문으로 근거 7개를 확인하는 단계 (`data-pipeline/liquidation.py`) |

직접 근거 검증기(SPEC 2.6)는 청산 이벤트가 있는 거래에 `liquidation` 상태만 붙이고 더 보지 않는다. 청산 판정기는 그 거래만 다시 열어 판정한다. 직접 근거 검증기의 결과(상태·근거·주체)는 바꾸지 않는다.

## 1. 흐름

```
직접 근거 검증기 결과 (results.json, predictions*.json)
  -> 청산 이벤트가 있는 거래만 고름 (liquidation_episodes)
  -> 거래마다 청산 복원·가격·자금 흐름·근거 7개 (Judge.judge)
  -> results.json, masked-summary.md            (radius-data/liquidation/<실행>/)
  -> 주소 단계 (screen_scoring.apply(..., liquidation=문서))
  -> 화면 데이터 (mockup-data/export_liquidation.py -> mockup-data/liquidation.json)
```

| 단계 | 입력 | 처리 | 출력 | 파일 |
| --- | --- | --- | --- | --- |
| 1. 판정 | 검증기 결과 문서, 기존 검증기 캐시(읽기 전용) | 청산 이벤트가 있는 거래마다 근거 7개와 상태 4개 중 하나 | `<out>/results.json`, `<out>/masked-summary.md`, 새 원문 캐시 | `data-pipeline/liquidation.py` |
| 2. 주소 단계 | 1단계 `results.json` | 이 주소가 보낸 청산 검증 거래를 독립 청산으로 셈 | `review_report.json` 의 `liquidation`, `scoring.independent_liquidation_episodes` | `screen_scoring.py`, `build_screen_report.py --liquidation` |
| 3. 화면 | 실행 4개의 `results.json`, 예비 라벨, 알려진 5개 수집 원문 | ETH·소수 자릿수로만 환산. 비공개 실행은 주소를 가리고 블록·시각·해시를 빼며 금액을 유효숫자 3자리로 줄임 (10.2) | `mockup-data/liquidation.json` | `mockup-data/export_liquidation.py` |
| 4. 실시간 판정 | 주소 하나 | 검증기 실행 뒤 같은 `judge_result` 로 청산 판정, 같은 단계 규칙 | `live_screen.screen_address` 반환의 `liquidation` | `data-pipeline/live_screen.py` |

## 2. 지원하는 청산 이벤트

| 프로토콜 (`protocol`) | 이벤트 | 내는 컨트랙트 | 복원하는 값 |
| --- | --- | --- | --- |
| `aave_v3` (Aave V3 와 같은 형식의 포크) | `LiquidationCall(address,address,address,uint256,uint256,address,bool)` | 풀 | topic: 담보 자산, 부채 자산, 차입자. data: `debtToCover`, `liquidatedCollateralAmount`, 청산자, `receiveAToken` |
| `compound_v2` (Compound V2 포크) | `LiquidateBorrow(address,address,uint256,address,uint256)` | 빌려준 cToken | data: 청산자, 차입자, `repayAmount`, 담보 cToken, `seizeTokens` |
| `morpho_blue` | `Liquidate(bytes32,address,address,uint256,uint256,uint256,uint256,uint256)` | Morpho Blue `0xbbbbbbbbbb9cc5e90e3b3af64bdaf62c37eeffcb` 만 | topic: 시장 id, caller, 차입자. data: `repaidAssets`, `repaidShares`, `seizedAssets`, … |

같은 형식이라도 Morpho Blue 가 아닌 컨트랙트가 낸 `Liquidate` 는 해석하지 않는다. Compound III(Comet) 의 `AbsorbDebt`·`AbsorbCollateral`·`BuyCollateral` 은 알아보지만 해석하지 않고(`unsupported_liquidations`) 근거를 `pending` 으로 둔다.

## 3. 함수

순수 함수:

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `decode_liquidation(log)` | 영수증 로그 1개 | dict | `protocol`(지원 안 하면 없음), `liquidator`, `borrower`, `debt`, `collateral`, 프로토콜별 값(`receive_atoken`, `seize_tokens`, `market_id`) |
| `nearest_transfer(transfers, used, at, token, sender, recipient, amount=None, max_amount=None)` | Transfer 목록, 이미 쓴 로그 번호, 이벤트 로그 번호, 조건 | Transfer 또는 없음 | 조건에 맞고 아직 안 쓴 Transfer 중 이벤트 로그와 가장 가까운 것 |
| `legs_of(liq, meta, transfers, used)` | 청산, 프로토콜 정보 | `{repay, seize}` | 프로토콜별 상환·압류 다리 (4절 규칙) |
| `redeem_events(logs, ctokens, accounts)`, `redeem_legs(redeems, underlying_of, transfers, used)` | 로그, 압류한 cToken, 주체 | 회수 다리 목록 | Compound V2: 주체가 같은 거래에서 압류 cToken 을 `Redeem` 해 기초 자산으로 바꾼 다리 (cToken 반납 + 기초 자산 수령 + `Redeem` 로그) |
| `explain_rest(classified, swaps, accounts, leg_indices)` | 분류, 스왑, 주체, 청산·회수 다리 번호 | (설명 여부, 설명 안 된 전송) | 청산·회수 다리를 뺀 나머지 Transfer 를 `direct_evidence.explain_transfers` 로 설명 |
| `realized_value(deltas, prices)` | 토큰별 순변화, wei/원시 단위 가격 | (wei, 가격 없는 토큰) | 청산자 쪽 순변화의 ETH 가치 |
| `bonus_gate(bonus, gross)` | 보너스 wei, 가스 전 실현 이익 wei | (상태, 설명) | 규칙 `bonus_share_min` |
| `price_basis_text(protocol, token, liq, meta)` | 프로토콜, 토큰, 청산, 프로토콜 정보 | 문자열 | `prices_wei_per_raw[].basis` 에 적는 가격 출처 (5절 표의 마지막 열) |
| `decide(gates, value_left_unlinked=False)` | 근거 7개, 로그 없이 나간 ETH 여부 | 상태 | 6절 |

원문 접근과 판정:

| 함수·클래스 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `LayeredSource(out, bases=(), key=None, offline=False, transport=None)` | 새 캐시, 기존 캐시 목록 | 객체 | `direct_evidence.Source` 와 같은 원문 저장. 기존 캐시(`bases`)는 읽기만 하고, 없을 때만 요청해 `out` 에 저장. `requests`, `by_method` 를 센다 |
| `Judge(src, to_block, shared_helpers=())` | 원문, 고정 종료 블록, 공유 보조 주소 | 객체 | 안에 `direct_evidence.Verifier` 를 하나 둔다 (스왑 해석·공개 시장 확인을 그대로 씀) |
| `Judge.call(to, data, block)` | 호출 대상, calldata, 블록 | (결과 또는 없음, 원문 위치) | `eth_call` 메모. 노드가 오류로 답하면(revert·거절, `RPCError`) 없음으로 둔다. 캐시 체크섬 불일치 같은 원문 무결성 오류(`ValueError`)는 삼키지 않고 멈춘다 |
| `Judge.aave(liq, block)`, `Judge.compound(liq, block)`, `Judge.morpho(liq, block)` | 청산, 블록 | (정보, 가격, 근거, 문제) | 프로토콜 정보와 직전 블록 오라클 가격 (5절) |
| `Judge.generic_markets(record, receipt, classified, decoded, accounts, protocol_contracts)` | | 공개 시장 다리 | 규칙 `generic_market` |
| `Judge.judge(episode)` | 검증기 에피소드 1개 | 판정 기록 | 7절 모양 |
| `liquidation_episodes(result)` | 검증기 결과 문서 | 에피소드 목록 | `events.liquidation` 이 있는 것만 |
| `judge_result(src, result, progress=None)` | 원문, 검증기 결과 | 판정 기록 목록 | 블록·거래 순. 주체와 공유 보조 주소는 검증기 결과에서 그대로 가져와 두 판정이 같은 주체를 본다 |
| `summarize(records, scanned)`, `masked_summary(doc)` | | 요약, 가린 Markdown | 상태·근거·사유·프로토콜별 개수, 보너스·순수익·가스 합계 (송신 EOA 별 포함) |

`screen_scoring.py` 에 더한 것:

| 함수 | 설명 |
| --- | --- |
| `liquidation_episodes(liquidation, address)` | 버전이 `LIQUIDATION_VERSIONS` 에 있고, 거래 해시가 구체적이고, 근거가 정확히 7개이며, 상태가 근거와 맞는 문서만 받는다. 이 주소가 보낸(`eoa`) 거래 중 7개 모두 `met` 이고 근거가 붙은 것을 돌려준다. 어긋나면 `ValueError` |
| `score(..., liquidation=None)`, `apply(..., liquidation=None)` | 독립 청산 수를 세어 단계에 반영(8절). `liquidation` 을 주지 않으면 출력은 예전과 바이트 단위로 같다 |

## 4. 다리 복원 규칙

| 프로토콜 | 상환 다리 | 압류 다리 | 프로토콜 정보 (eth_call) |
| --- | --- | --- | --- |
| `aave_v3` | 부채 자산 `debtToCover` 를 청산자 → 부채 aToken | 담보 자산 `liquidatedCollateralAmount` 를 담보 aToken → 청산자 | `getReserveData(asset)` 의 word 8 (aToken)·10 (변동 부채 토큰), 블록-1. aToken 의 `UNDERLYING_ASSET_ADDRESS()` 가 자산과 같아야 함. `receiveAToken=true` 는 해석하지 않음 |
| `compound_v2` | 기초 자산 `repayAmount` 를 청산자 → 빌려준 cToken | 담보 cToken 을 차입자 → 청산자 (`seizeTokens` 이하, 나머지는 프로토콜 몫) | `underlying()`, `comptroller()`. 담보·부채 cToken 의 comptroller 가 같아야 함. 네이티브 ETH cToken(underlying 없음)은 보류 |
| `morpho_blue` | 대출 토큰 `repaidAssets` 를 청산자 → Morpho | 담보 토큰 `seizedAssets` 를 Morpho → 청산자 | `idToMarketParams(id)` → 대출 토큰, 담보 토큰, 오라클 |

다리 Transfer 는 `nearest_transfer` 로 이벤트에 가장 가까운 것을 고르고, 한 번 쓴 로그는 다른 청산에 쓰지 않는다. 다리를 찾지 못하면 `repay_seize_recovered` 가 `pending` 이다.

## 5. 가격과 ETH 환산

| 프로토콜 | 가격 (모두 거래 블록-1 의 eth_call) | wei / 원시 단위 | `basis` (결과에 적는 출처) |
| --- | --- | --- | --- |
| `aave_v3` | `ADDRESSES_PROVIDER()` → `getPriceOracle()` → `getAssetPrice(asset)` (USD 8자리) | `P × 1e18 / (10^decimals × P_WETH)` | `Aave V3 계열 oracle at block-1 / the same oracle's WETH price` |
| `compound_v2` | `comptroller.oracle()` → `getUnderlyingPrice(cToken)` (USD × 1e36 / 10^decimals). WETH 시장은 `getAllMarkets()` 중 `underlying()` 이 WETH 인 cToken | 기초 자산: `P(cToken) / P(WETH 시장)` (두 값 모두 원시 단위당 USD × 1e36 이라 비율이 곧 wei/원시 단위) | `Compound V2 계열 oracle at block-1 / the same oracle's WETH price` |
| `compound_v2` 압류 cToken | 블록-1 의 `exchangeRateStored()` | `exchangeRateStored() / 1e18` × 기초 자산 가격. 같은 거래에서 회수했어도 이 값을 쓴다 | `Compound V2 계열 exchangeRateStored() at block-1 x underlying oracle price` |
| `compound_v2` 압류 cToken (`exchangeRateStored` 를 못 읽을 때만) | 같은 거래의 `Redeem` | 회수 비율(받은 기초 자산 / 반납한 cToken) × 기초 자산 가격 | `redeem rate in this transaction x underlying oracle price` |
| `morpho_blue` 담보 | 시장 오라클 `price()` = 대출 원시 단위 / 담보 원시 단위 × 1e36 | `price / 1e36` × 대출 토큰의 wei/원시 단위 | `Morpho Blue market oracle price() at block-1 x loan token in ETH` |
| `morpho_blue` 대출 토큰 | 대출 토큰이 WETH 면 1. USDC 면 Uniswap V3 WETH/USDC 0.05% 풀 `slot0` (블록-1, 검증기 `gas_in` 과 같은 풀). 그 밖의 대출 토큰이나 `slot0` 를 못 읽은 경우는 환산하지 않음 (`pending`) | WETH 1, USDC `2^192 / sqrtPriceX96^2` | `WETH = ETH 1:1`, `Uniswap V3 WETH/USDC 0.05% slot0 at block-1` |

WETH 는 1 ETH 로 둔다. 같은 거래에 여러 청산이 있으면 먼저 얻은 가격을 쓴다. 가격을 얻지 못한 토큰이 청산자 순변화에 남으면 `net_profit` 이 `pending` 이다.

가스: `gasUsed × effectiveGasPrice`(L2 실행) + 영수증 `l1Fee`(L1 데이터). 송신 EOA 가 낸다.

## 6. 근거 7개와 상태

| 순서 | 근거 (`gates`) | `met` 조건 | 그 밖 |
| --- | --- | --- | --- |
| 1 | `successful_execution` | 영수증 `status=0x1` | 실패면 `not_met`, 상태 `hold` |
| 2 | `liquidation_event` | 지원하는 청산 이벤트가 있고 청산자가 주체 묶음(송신 EOA, 호출 컨트랙트, 검증기의 보조 실행 주소, 이 거래에서 주체와 토큰을 주고받은 컨트랙트. 청산된 차입자와 주고받은 것은 연결로 치지 않음) 안 | 청산자가 밖이면 `not_met`. 해석 못 한 청산 이벤트만 있으면 `pending` |
| 3 | `repay_seize_recovered` | 모든 청산의 상환·압류 다리를 찾았고, 프로토콜 정보·오라클 조회에 문제(`problem`)가 없음. 가격 자체는 조건이 아니다: 문제 없이 한쪽 가격만 빠질 수 있고(예: Aave 토큰의 `decimals()` 를 못 읽음), 그때는 보너스를 못 구해 `bonus_source` 가 `pending` 이라 상태는 `hold` | `pending` |
| 4 | `complete_cash_flow` | 주체의 모든 Transfer 가 청산·회수 다리, 해석된 스왑, 공개 시장 다리, 상환된 플래시론으로 설명되고 네이티브 ETH 잔고가 맞음 (`direct_evidence.native_reconciliation`, 로그 없이 나간 ETH 는 지출로) | `pending` |
| 5 | `net_profit` | 청산자 쪽 토큰 순변화를 오라클 가격으로 합한 값 − 가스 > 0 | 자금 흐름이 맞았는데 0 이하면 `not_met`. 흐름을 못 맞췄거나 가격이 없으면 `pending` |
| 6 | `bonus_source` | 보너스 > 0, 가스 전 실현 이익 > 0, `min(보너스, 이익) / 이익 ≥ 0.7` | 보너스 ≤ 0 이거나 비중 < 0.7 이면 `not_met`, 그 밖 `pending` |
| 7 | `alternatives` | 유동성 추가·회수·수수료 청구, 상환되지 않은 플래시론, 다른 컨트랙트의 대출 이벤트(그 컨트랙트가 이 거래 Transfer 에 끼었을 때), NFT·ERC-6909 이동, 해석 못 한 청산 이벤트가 없음. 해석 못 한 나머지 이벤트는 `side_events` 로 인정될 때만 | 대안 이벤트가 보이면 `alternative_observed`, 자금 흐름 전이라 미식별 이벤트를 배제 못 하면 `pending` |

상태 (`episodes[].status`):

| 값 | 화면 이름 | 조건 |
| --- | --- | --- |
| `liquidation_validated` | 청산 검증 | 7개 모두 `met` |
| `liquidation_unprofitable` | 순수익 없음 | `net_profit=not_met` 이고 1~4번이 `met`, 로그 없이 나간 ETH 가 없음 |
| `liquidation_not_subject` | 청산자 아님 | `liquidation_event=not_met` (청산은 있으나 이 거래 주체의 것이 아님) |
| `hold` | 보류 | 그 밖. 청산이 아니라는 뜻도, 수익이 없다는 뜻도 아님 |

## 7. 규칙 이름 (`RULES`, 결과의 `rules` 와 `episodes[].rules_applied`)

| 이름 | 내용 |
| --- | --- |
| `liquidator_in_subject_group` | 청산자는 송신 EOA, 호출 컨트랙트, 검증기의 보조 실행 주소, 또는 이 거래에서 그들과 토큰을 주고받은 컨트랙트여야 한다. 청산된 차입자와의 Transfer 는 연결로 치지 않는다(Compound 압류 Transfer 는 차입자 → 청산자라, 차입자가 주체 묶음에 있으면 제3자 청산이 주체 것으로 잡힐 수 있음). 아니면 `liquidation_not_subject` |
| `aave_v3_reserve_legs` | Aave V3 상환·압류 다리 (4절) |
| `compound_v2_seize_redeem_legs` | Compound V2 상환·압류·회수 다리 (4절) |
| `morpho_blue_market_legs` | Morpho Blue 상환·압류 다리 (4절) |
| `oracle_price_previous_block` | 두 쪽 모두 그 프로토콜 오라클의 블록-1 값으로 평가 |
| `eth_unit_from_protocol_oracle` | ETH 값 = 오라클 값 / 같은 오라클의 WETH 가격. Morpho 는 5절. 청산 하나라도 ETH 가격을 얻었을 때 `rules_applied` 에 남는다 |
| `protocol_internal_events` | 청산된 프로토콜 자신의 컨트랙트(풀, aToken·부채 토큰, cToken, comptroller, Morpho)가 낸 대출·미식별 이벤트는 청산의 일부이지 대안이 아니다 |
| `generic_market` | 검증기와 같다. 해석 못 한 시장이 이 거래에서 한 토큰을 받고 다른 한 토큰을 냈고, 코드와 자기 로그가 있고, 블록 -15~+14 에 무관한 송신자가 썼으면 스왑 다리 하나로 센다 |
| `reward_accounting_without_transfer` | 자금 흐름이 맞았을 때, 이 거래의 어떤 Transfer 에도 끼지 않은 컨트랙트(압류 때 불리는 보상 분배기 등)의 대출·보상 이벤트는 아무것도 옮기지 않았으므로 대안이 아니다 |
| `bonus_share_min` | 가스 전 실현 이익이 양수이고 보너스 / 0.7 이하여야 한다(이익의 70% 이상이 보너스). 더 크면 이익이 다른 곳에서 왔다 |
| `native_outflow_as_cost` | 검증기와 같다. 로그 없이 묶음 밖으로 나간 네이티브 ETH 는 지출로 센다. 이익으로 세지 않는다 |
| `unlinked_value_blocks_negative` | 검증기와 같다. 로그 없이 나간 ETH 가 있으면 `net_profit=not_met` 이어도 `liquidation_unprofitable` 대신 `hold` (빠진 이익이 그 ETH 일 수 있음) |
| `side_events_not_alternatives` | 검증기와 같다. 자금 흐름이 맞았을 때 주체, 정확히 정산된 시장, Transfer 에 끼지 않은 컨트랙트의 미식별 이벤트는 대안이 아니다 |

`MIN_BONUS_SHARE = 7/10` 은 판정 기준 v2 의 `min_price_gap_share` 와 같은 값을 쓴 탐색값이다. 보정하지 않았다.

## 8. 주소 단계

`screen_scoring.score` 의 결정 순서 (위에서 처음 맞는 것):

| 값 | 화면 이름 | 조건 |
| --- | --- | --- |
| `arbitrage_strong` | 아비트라지 정황 강함 | SPEC 5.1 그대로 |
| `arbitrage_episode` | 아비트라지 에피소드 근거 | SPEC 5.1 그대로 |
| `liquidation_strong` | 청산 봇 정황 강함 | 독립 청산(이 주소가 보낸 `liquidation_validated` 거래, 아비트라지 에피소드와 해시가 겹치지 않음) 2개 이상, 점수 ≥ 2, 매도 관측 부족 아님 |
| `liquidation_episode` | 청산 에피소드 근거 | 독립 청산 1개 이상이고 위 조건은 아님. 봇 여부는 보류 |
| `pending_data`, `automation_suspect`, `insufficient` | | SPEC 5.1 그대로 |

청산 단계를 아비트라지 단계 뒤에 둔 까닭: 청산 판정을 넣어도 아비트라지 단계로 정해진 주소는 바뀌지 않게 하기 위해서다. 그래서 두 판정을 모두 받은 주소는 아비트라지 단계로 보이고, 독립 청산 수는 `independent_liquidation_episodes` 로 따로 남는다.

`apply` 는 `liquidation` 을 받으면 `result.liquidation = {version, sha256, validated_tx_hashes}` 를 더한다. 화면 행(`export_screen_review.address_row`)에는 `liquidation{version, sha256, validated}` 와 `independent_liquidation_episodes` 가 이때만 생긴다.

## 9. 명령과 파라미터

```
python3 data-pipeline/liquidation.py --results <검증기 결과> --out <폴더> --cache <새 캐시>
    [--base-cache <기존 캐시>]... [--offline] [--min-interval 0.25]
```

| 파라미터 | 기본값 | 뜻 |
| --- | --- | --- |
| `--results` | (필수) | `direct_evidence.py` 의 `results.json` 또는 `predictions*.json` |
| `--out` | (필수) | `results.json`, `masked-summary.md` 를 쓸 폴더 |
| `--cache` | (필수) | 새 원문 응답을 쓸 폴더 |
| `--base-cache` | 없음 (여러 번 줄 수 있음) | 읽기만 하는 기존 캐시 |
| `--offline` | 꺼짐 | 네트워크 없이 캐시만 읽음. 캐시에 없으면 오류 |
| `--min-interval` | 0.25초 | 요청 간격 (초당 4건 이하). `live_screen.Transport(retries=8, backoff=2)` 로 429 에 지수 대기 |

데이터: Alchemy Base 무료 플랜만 쓴다. `eth_getTransactionReceipt`, `eth_call`(블록-1), `eth_getBalance`, `eth_getCode`, `eth_getLogs`(10블록 창, 공개 시장 확인), `eth_getTransactionByHash`, `eth_getBlockByNumber`(같은 블록의 같은 묶음 거래). trace·debug 는 쓰지 않는다. 키는 출력·로그·결과에 넣지 않는다.

## 10. 데이터 형식

### 10.1 `<out>/results.json`

| 키 | 내용 |
| --- | --- |
| `version`, `generated_at`, `code_sha256` | `liquidation-v1`, 생성 시각, `liquidation.py` 해시 |
| `source` | `{name, sha256, verifier, to_block}` 입력 검증기 결과 |
| `cache`, `base_caches`, `new_requests`, `new_requests_by_method`, `http{requests, retried}` | 원문 캐시와 이번 실행의 새 요청 수 |
| `summary` | `scanned_transactions`, `total`, `by_eoa` (상태별 수, `gate_status`, `reasons`, `protocols`, `liquidation_events`, `bonus_wei_sum`, `bonus_valued`, `validated_net_wei_sum`, `gas_wei_sum`) |
| `rules`, `gates`, `min_bonus_share`, `scope` | 7절 규칙, 근거 순서, 0.7 |
| `episodes[]` | 거래별 판정 기록 (아래) |

`episodes[]` 의 주요 키: `tx_hash`, `block_number`, `tx_index`, `timestamp`, `eoa`, `contract`, `frame_address`, `receipt`, `verifier_status`, `subject{…, linked_liquidators, accounts}`, `gas{fee_wei, l2_execution_wei, l1_data_wei, payer}`, `liquidations[]{protocol, emitter, liquidator, borrower, meta, problem, repay_log, seize_log, debt_token, debt_amount, collateral_token, collateral_amount, debt_value_wei, collateral_value_wei, bonus_wei}`, `unsupported_liquidations`, `redeems`, `swaps`, `generic_markets`, `flash`, `flash_loan_funding`, `unexplained_transfers`, `native_reconciliation`, `net_token_deltas`, `prices_wei_per_raw{wei, basis}`, `money{bonus_wei, gross_wei, gas_wei, net_wei, verified, bonus_share}`, `value_left_unlinked_wei`, `side_events`, `tokens{symbol, decimals}`, `gates`, `status`, `reasons`, `rules_applied`.
wei 값은 정수가 아닐 수 있어(오라클 비율) 소수 문자열로 둔다. 근거마다 `evidence[]` 에 로그 번호와 원문 파일 위치(`responses/<sha>.json`)가 붙는다.

### 10.2 `mockup-data/liquidation.json` (`export_liquidation.py` 출력, 화면 `#/liquidation` 입력)

| 키 | 내용 |
| --- | --- |
| `meta` | 버전, 근거, 규칙, `min_bonus_share`, 입력 4개의 파일·SHA-256, 생성기 해시, `scope` |
| `runs.{known_arb5, controls, random300, answer_set}` | 검사 거래 수, 상태별 수, 근거별 상태, 프로토콜, 보너스·순수익·가스 합계(ETH), 송신 EOA 별 수, 거래별 상세(`episodes[]`, 아래) |
| `addresses` | 무작위 300개 중 청산 거래가 있는 주소별 상세 (가리지 않음). 주소 상세 '청산 근거' 가 읽는다 |
| `stages.known_arb5` | 알려진 5개 EOA 의 단계·점수·독립 아비트라지·독립 청산·관측 행 수 (주소 가림. 관측 구간 시각 `window` 는 싣지 않음) |
| `agreement` | 예비 라벨의 청산 표시와 영수증 청산 이벤트의 일치, 표본별 Wilson 95% 구간 |

`episodes[]` 의 키: `id`, `tx`, `block`, `time`, `eoa`, `contract`, `status`, `liquidations[]{log_index, protocol, emitter, borrower, debt, collateral, bonus_eth, repay_log, seize_log}`(`debt`·`collateral` = `{token, symbol, amount, raw, value_eth}`), `unsupported`, `money{bonus_eth, gross_eth, gas_eth, l2_eth, l1_eth, net_eth, bonus_share, verified, left_unlinked_eth}`, `flash_loan`, `flash_repaid`, `swaps`(해석된 스왑 수), `generic_markets`(공개 시장 확인을 통과한 거래 상대 수, `swaps` 에 들지 않음), `gates[]{id, status, detail, log_indices, rpc_sources}`, `reasons`, `rules`.

비공개로 받은 주소의 실행(`known_arb5`, `controls`)은 다음처럼 낮춰 싣는다. 블록 번호·초 단위 시각·가린 해시가 한 행에 함께 있으면 공개 블록 탐색기에서 그 블록을 열어 전체 주소를 바로 되찾을 수 있기 때문이다.

| 값 | 공개 표본 (`random300`, `answer_set`) | 비공개 실행 (`known_arb5`, `controls`) |
| --- | --- | --- |
| `id` / `tx`, `block`, `time` | 없음 / 전체 해시, 블록, 시각 | `청산 01` 부터의 순번(블록 순) / 모두 없음 |
| 주소 (`eoa`, `contract`, `emitter`, `borrower`, `token`) | 전체 | `0x1234…abcd` |
| 금액 (`amount`, `value_eth`, `money.*`, `bonus_eth`, `bonus_share`) | 그대로 (ETH 12자리) | 유효숫자 3자리 |
| `raw` (원시 수량) | 그대로 | 없음 |
| `gates[].detail` | 그대로 | 주소는 가리고 해시는 지우며, 4자리 이상 숫자는 유효숫자 3자리 |
| `by_eoa[].bonus_eth`, `validated_net_eth` | 그대로 | 유효숫자 3자리 (거래가 하나뿐인 EOA 의 합계는 곧 그 거래의 금액) |

실행 전체 합계(`bonus_eth`, `validated_net_eth`, `gas_eth`)는 수십 건을 더한 값이라 그대로 둔다.

## 11. 화면

| 위치 | 파일 | 내용 |
| --- | --- | --- |
| `#/liquidation` | `mockup-data/app/js/71-liquidation.js` (`renderLiquidation`) | 근거 7개 설명, 규칙 목록, 실행 4개 결과, 알려진 5개의 근거별·EOA별 표, 알려진 5개 EOA 단계, 예비 라벨 대조, 청산 거래별 상세(펼침), 한계 |
| 주소 상세 '청산 근거' | `lqAddressSection(addr, x)` (67-screen.js 의 '거래 근거' 다음) | 청산 거래가 있을 때만. 실시간 판정이면 `live.liquidation` |
| 주소 목록·단계 | `67-screen.js` `SR_GROUP`, `SR_LIQ`, `SR_NEXT`, `srDecided` | 청산 단계 이름·다음 확인·필터 단추(해당 주소가 있을 때만) |
| 사이드바·경로 | `00-core.js`, `10-router.js` | `#/liquidation` |
| 데이터 싣기 | `mockup-data/build_mockup.py` | `liquidation.json` 이 있으면 `D.liquidation` (story.html 에는 싣지 않음) |

## 12. 다시 만드는 순서 (오프라인)

연구 폴더 루트(`radius-data/` 가 있는 곳)에서 실행한다. 병합 전에는 루트 체크아웃에 `liquidation.py` 가 없으므로, `data-pipeline/`·`mockup-data/` 를 이 갈래 워크트리의 파일 경로로 바꿔 실행한다(출력은 같다).

```
R=radius-data   # 레포 밖
python3 data-pipeline/liquidation.py --results $R/direct_evidence/known_arb5_v2/results.json --out $R/liquidation/known_arb5 --cache $R/liquidation/cache --base-cache $R/direct_evidence/cache --offline
python3 data-pipeline/liquidation.py --results $R/direct_evidence/controls_v2/results.json   --out $R/liquidation/controls   --cache $R/liquidation/cache --base-cache $R/direct_evidence/cache --offline
python3 data-pipeline/liquidation.py --results $R/direct_evidence/random300_v2/results.json  --out $R/liquidation/random300  --cache $R/liquidation/cache --base-cache $R/direct_evidence/cache --offline
python3 data-pipeline/liquidation.py --results $R/answer_set/predictions_v2.json             --out $R/liquidation/answer_set --cache $R/liquidation/cache --base-cache $R/answer_set/raw --offline
python3 data-pipeline/build_screen_report.py --all-results $R/random300/review-v3/results.json --selected-dir $R/random300/selected-v4 --reference $R/random300/source_detail.txt --out $R/liquidation/deliverables-v9-liquidation --direct-evidence $R/direct_evidence/random300_v2/results.json --liquidation $R/liquidation/random300/results.json
python3 mockup-data/export_screen_review.py      # 기본 입력 deliverables-v9-liquidation
python3 mockup-data/export_liquidation.py
bash deploy/build.sh
```

`build_screen_report.py` 는 연구 폴더 루트에서 상대 경로로 실행해야 `review_report.json` 안 원문 경로가 v8 과 같은 모양(`radius-data/…`)이 된다.
