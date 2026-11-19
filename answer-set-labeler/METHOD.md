# 독립 라벨러 방법 (blind 328건)

작성: independent-agent. 입력은 `../blind_list.txt`(328 해시, 파일 순서대로 `B001`…`B328`)와 라벨 작성 기준(LABEL_GUIDE.md) 뿐이다.
다른 팀의 디코더·예측·키 파일은 열지 않았다. 코드는 전부 이 폴더에서 새로 작성했다.

## 실행

```
python3 label.py            # 캐시에 없는 요청만 Alchemy 로 보냄 (키는 ../../../../.env 에서 읽고 출력·저장하지 않음)
python3 label.py --offline  # cache/ 만 사용. 네트워크 요청 0건으로 labels.csv 를 똑같이 다시 만든다
```

| 파일 | 역할 |
| --- | --- |
| `rpc.py` | JSON-RPC 호출 + 캐시. 요청마다 `cache/<sha256(method+params)>.json` 한 파일 (원문 응답, 오류 응답 포함) |
| `keccak.py` | 순수 Python Keccak-256. 이벤트 topic 과 함수 selector 를 시그니처에서 직접 계산 |
| `decode.py` | 이벤트 디코더, 풀 토큰 조회(`token0()/token1()` 를 거래 블록에서 `eth_call`), V4 풀 키 조회 |
| `analyze.py` | 거래별 사실 추출: 토큰 이동, 스왑 간선, 보낸 쪽, 네이티브 ETH 대조 |
| `price.py` | 블록-1 시점 온체인 가격 |
| `label.py` | 규칙 판정 + `manual.py` 의 수동 판정 적용 → `labels.csv` |
| `manual.py` | 수동 판정 4건(이유 포함) |
| `show.py`, `flows.py`, `dump.py`, `audit.py`, `prefetch.py` | 사람이 흐름을 읽고 점검할 때 쓴 보조 스크립트 (결과에 영향 없음) |

## 디코딩한 이벤트

topic 은 모두 `keccak.py` 로 시그니처에서 계산했다.

- 토큰: ERC-20 `Transfer`(topic 3개, 4개짜리 ERC-721 은 제외), WETH(0x4200…0006) `Deposit`/`Withdrawal`, Uniswap V4 PoolManager 의 ERC-6909 `Transfer`(claim 은 기초 통화로 계산)
- 스왑: Uniswap V2 `Swap(address,uint256,uint256,uint256,uint256,address)`, Aerodrome V2 `Swap(address,address,uint256,uint256,uint256,uint256)`, Uniswap V3/Slipstream `Swap(...int24)`, PancakeSwap V3(필드 2개 추가), Uniswap V4 `Swap(bytes32,...)`(이벤트 값은 스왑하는 쪽 기준이라 부호를 뒤집어 풀 기준으로 바꿈. 토큰과 대조해 확인함), Balancer V2 `Swap(bytes32,address,address,uint256,uint256)`
- 청산: Aave `LiquidationCall`, Morpho Blue `Liquidate`, Compound V2 `LiquidateBorrow`, Compound III `AbsorbCollateral`
- 플래시론: Balancer V2 `FlashLoan`, Morpho `FlashLoan`, Aave V3 `FlashLoan`, Uniswap V3 `Flash`
- 유동성: V2 `Burn`(Uniswap 형식과 Aerodrome 형식), V3 `Burn`/`Collect`/`Mint`, V4 `ModifyLiquidity`
- 기타: ERC-4337 `UserOperationEvent`, CoW `Trade`

풀 토큰은 V2/V3 계열은 `token0()/token1()` 를 거래 블록에서 `eth_call` 로 얻는다. V4 는 PositionManager(0x7c5f…9bdc) 의 `poolKeys(bytes25)` 로 얻는다. 거기 등록되지 않은 V4 풀(B208 등)은 같은 거래에서 PoolManager 로 들어오고 나간 토큰 중 스왑 금액과 정확히 같은 것으로 정한다.
디코드하지 못한 DEX(Balancer V3 Vault, 알 수 없는 PMM 등)는 일반 흐름으로 처리한다. 보낸 쪽이 아닌 **코드가 있는 주소**가 이 거래에서 한 토큰을 순수령하고 다른 토큰을 순지급했으면 그 주소를 시장(풀)으로 본다. 단 LP 이벤트를 낸 풀과 CoW 주문자는 제외한다.

## 정의

### 보낸 쪽 (S)
1. 거래를 보낸 EOA (`from`)
2. 호출된 컨트랙트 (`to`). `to` 가 ERC-4337 EntryPoint(v0.6/v0.7) 이면 `UserOperationEvent` 의 sender 도 포함한다.
3. **실행 주소**: 보낸 쪽도 아니고 풀/PoolManager/Vault/WETH/LP 풀/CoW 주문자도 아니면서, 이 거래에서 토큰을 받고 보내기도 했는데 모든 토큰의 순변화가 0 인 주소(자금만 거쳐 간 라우터·실행기).
4. **이익 수령 주소**(순환이 있을 때만): 보낸 쪽이 순환 잉여를 갖고 있지 않은데, 순환 토큰 하나만 순수령하고 다른 역할이 없는 주소가 있으면 포함한다. 그 토큰을 보낸 쪽에게서 받았거나, V4 PoolManager 에서 take/claim 으로 받았거나, 스스로 첫 풀에 자금을 넣은 자본 보유 주소여야 한다. 후보가 여럿이면 보낸 쪽이 처음 내보낸 토큰과 같은 토큰의 최대 수령자 하나만 넣고, 나머지는 제3자 지급(비용)으로 본다. 풀이 수수료를 보낸 주소나 전송세(transfer tax) 수령 주소는 제외한다.
   - 근거: 같은 봇이 거래마다 순환 잉여 전액을 같은 주소로 보낸다(예: 0xb88bb6 → 0xd9a9d9, 0x07b059 → 0x5b315b, 0xd8413b → 0x6b2312, 0x840769 → 0x0629da, 0x86d23b → 0xd2be32). 해당 27건의 arbitrage 와 5건의 not_arbitrage 노트에 수령 주소를 적었다.

### 순환
ETH 와 WETH 는 같은 자산으로 본다. 간선은 (시장, 들어간 토큰, 나온 토큰) 이다. 시장은 V2/V3 풀은 풀 주소, V4 는 pool id, Balancer V2 는 pool id, 일반 흐름 시장은 그 주소다. 출발 토큰 X 에서 시작해 X 로 돌아오는 간선 경로가 있고 **서로 다른 시장을 2곳 이상** 지나면 순환이다(깊이 8 이하, 간선 재사용 금지). 같은 풀을 왕복한 것(B042, B051, B054 등)은 순환으로 치지 않는다. CoW 주문자는 시장으로 보지 않는다.

### 이익
- 보낸 쪽 순변화 = S 에 속한 모든 주소의 ERC-20/WETH/V4 claim 순변화 + 네이티브 ETH 순변화(가스는 따로 계산하므로 다시 더해 줌).
- 네이티브 ETH: `eth_getBalance(블록-1)` 과 `eth_getBalance(블록)` 을 S 전원에 대해 잰다.
  - 같은 블록에 S 를 건드린 다른 거래가 없으면 잔액차가 곧 이 거래의 몫이다(`balance`, 172건).
  - 다른 거래가 있으면 블록 안 S 관련 거래 전부의 영수증에서 보이는 네이티브 흐름(WETH 언랩/랩, value, 가스)을 더해 잔액차와 비교한다. 같으면 `block-reconciled`(118건). 다른 거래가 모두 실패 거래이거나 단순 송금이라 숨은 이동이 있을 수 없으면 차이를 이 거래 몫으로 본다(`block-attributed`, 6건). 그 밖은 `unreconciled`(32건)이다. 이 경우 이 거래에 네이티브 관련 동작(S 의 언랩/랩, 경계를 넘는 value, 네이티브 V4 풀)이 없으면 0 으로 두고, 있으면 노트에 적고 사람이 판정했다.
- 조건 3: 순증가 토큰이 하나(P)이고, 다른 토큰 잔량은 P 이익의 1% 미만(먼지)이어야 한다. P 가 순환 토큰이 아니고 순환 잉여를 같은 거래 안에서 P 로 바꾼 경우(예: cbBTC 잉여 → WETH)는 노트에 그 사실을 적고 P 로 계산한다.
- 조건 4: `gas = gasUsed × effectiveGasPrice + l1Fee`(영수증 필드). `net_after_gas_wei_or_eth` 는 **wei** 단위의 (P 순증가 × 가격) − gas 이다.

### 가격(ETH 환산)
블록-1 상태에서 Uniswap V3 Base factory(0x3312…fdfd) 의 `getPool(token, WETH, fee)` 를 fee 100/500/3000/10000 에 대해 조회하고, `liquidity()` 가 가장 큰 풀의 `slot0().sqrtPriceX96` 을 쓴다. WETH 쌍이 없으면 token/USDC 풀과 USDC/WETH 풀을 이어 쓴다. 쓴 풀 주소와 블록을 노트에 남겼다. USDC 는 대부분 0x6c561b…1372 가 뽑혔다. 0xd0b53d…f224 와의 가격 차는 0.2% 정도였다. 먼지 판정에서 V3 풀이 없는 토큰은 그 거래 안 스왑 환율로 한 단계 환산한다.

### lp_redemption
보낸 쪽이 주인이거나 받는 쪽인 유동성 회수가 실제 금액과 함께 있고(V3 `Collect` 의 owner/recipient 가 S, V2 `Burn` 의 to 가 S, V4 `ModifyLiquidity` 음수 + sender 가 S 또는 PositionManager), 스왑만으로는 차익 네 조건이 성립하지 않으면 `lp_redemption` 이다. 금액 0 인 poke/수수료 정산과 다른 사람(훅 등)의 LP 조작은 세지 않는다.
대상: LP 포지션 회수, 리밸런싱·보상 복리화(Burn→스왑→Mint), LP 지분 토큰 소각으로 출발 토큰이 돌아온 경우(B057).

### liquidation
위 4종 청산 이벤트가 있으면 `liquidation` 이다. 이 표본에서는 0건이었다. 알려진 청산 시그니처 십여 개를 모든 로그에 대조해 봤고, 맞은 것은 B252 의 Liquity V2형 `Redemption` 하나뿐이었다(청산 아님).

## 결과

| label | 건수 |
| --- | --- |
| arbitrage | 186 |
| not_arbitrage | 117 |
| lp_redemption | 19 |
| unclear | 6 |
| liquidation | 0 |

- `liquidation` 열 = 1: 0건. `flash_loan` 열 = 1: 1건(B057, Balancer V2).
- arbitrage 의 출발(이익) 토큰: USDC 124, WETH 54, USDT 4, cbBTC 2, SOL 1, LSTEAK 1.
- 수동 판정 4건: B194, B252, B260(규칙 결과를 unclear 로 변경), B057(규칙 결과 lp_redemption 을 확인하고 이유를 기록).
- 규칙 판정 뒤 사람이 흐름을 직접 읽고 결과를 확인한 묶음: 이익 수령 주소 33건, lp_redemption 19건, unclear 6건, 네이티브 unreconciled 32건, 디코드 실패 간선 2건(B142, B326), 가스 대비 ±25% 이내의 경계 사례.

## 요청 수(네트워크, 캐시 파일 기준)

| method | 요청 수 |
| --- | --- |
| eth_call | 2519 |
| eth_getBalance | 1521 |
| eth_getTransactionReceipt | 893 |
| eth_getTransactionByHash | 893 |
| eth_getBlockByNumber | 195 |
| eth_getCode | 43 |
| eth_getBlockReceipts | 3 |
| 합계 | 6067 |

`eth_getBlockReceipts` 3건과 그에 딸린 `eth_getBalance` 일부는 탐색용이었다. B073/B200/B308 블록에서 SequencerFeeVault(0x4200…0011) 잔액 증가가 우선수수료 합과 정확히 같아 코인베이스 뇌물이 아님을 확인하는 데 썼고, label.py 는 쓰지 않는다. `--offline` 재실행 때 네트워크 요청은 0건이다. 재실행할 때마다 캐시 적중은 receipt 1268, tx 1268, eth_call 3970, getBalance 1604, getBlockByNumber 328, getCode 47 이다.

## 가장 어려웠던 사례 (id)

- **이익이 네이티브 ETH 로 보낸 쪽 밖으로 나감**: B073, B200, B308(잔액 대조로 확정되어 자동 unclear), B194, B260(같은 봇인데 블록 대조 불가 → 수동 unclear). trace 없이는 수령 주소를 알 수 없다.
- **상환(Redemption) 차익**: B252. 풀 스왑이 아닌 프로토콜 상환을 거쳐 돌아오고, 이익이 가스의 1.02배다.
- **이익 수령 주소 해석**: B036·B066·B206 등(0x5b315b 가 자본 보유 겸 수령), B137(보낸 쪽은 손실이지만 수령 주소가 더 받음), B320·B037(수령 후보 둘), B185(전송세 수령자 배제), B266(먼지 잔량 + 수령 주소).
- **잉여 환전**: B269(cbBTC 잉여 → ETH, 가스 미달), B072·B228(USDC 잉여 일부를 ETH 로 바꿔 S 밖으로 보내고 나머지 USDC 만으로 가스 초과).
- **경계 사례**(이익/가스 비율): B063 1.016, B168 1.024, B088 1.024, B281 1.038, B182 1.042(보낸 쪽 몫만 셈. 0xa029dc 몫은 제3자 지급), B001 0.964, B146 0.957, B035 0.948. USDC 환산 풀을 바꾸면 ±0.2% 움직인다.
- **LP 계열 구분**: B057(지분 토큰 소각 → V3 회수), B190(V4 포지션 리밸런싱), B141·B148(대량 LP 회수 + 소량 스왑).
- **배치/대행 거래**: B119, B180(CoW 정산. 주문자를 시장에서 빼지 않으면 가짜 순환이 생김), B105, B008(1inch 대행).

## 기준에서 모호했던 점과 처리

1. **보낸 쪽 범위**: 기준에는 EOA, 호출 컨트랙트, 그 거래에서만 쓰인 실행 주소만 있다. 그런데 봇이 순환 잉여 전액을 고정 주소로 보내는 경우가 33건이라, 기준대로만 하면 모두 "순증가 없음"이 된다. 위 4번 규칙(이익 수령 주소)으로 넣었고, 모든 해당 노트에 주소를 적었다. "그 거래에서만 쓰였는지"는 이력 없이 확인할 수 없어서 "순변화 0 인 경유 주소"로 대신했다.
2. **다른 토큰이 남지 않음**: 반올림 먼지를 실패로 볼지 정해져 있지 않다. 이익의 1% 미만 잔량은 무시했다(B266, B307 두 건).
3. **출발 토큰 ≠ 이익 토큰**: 순환 잉여를 같은 거래 안에서 다른 토큰(주로 ETH)으로 바꾼 경우다. 조건 2·3 의 취지대로 순환 토큰으로 이익을 냈다고 보고, 최종 토큰 기준으로 가스와 비교했다.
4. **lp_redemption 범위**: "출발 토큰이 유동성 회수로 돌아온다"를 넓게 읽었다. 보낸 쪽이 자기 유동성을 회수한 거래는 스왑만으로 차익이 성립하지 않는 한 모두 lp_redemption(리밸런싱·인출 포함)으로 두었다. 좁게 읽으면 B057 만 해당하고 나머지 18건은 not_arbitrage 다.
5. **"직전 가격"**: 블록-1 상태의 최대 유동성 Uniswap V3 풀 mid price 로 정했다.
6. **ETH 와 WETH**: 같은 자산으로 합쳤다. V4 ERC-6909 claim 은 기초 통화로 계산했다(B082, B122, B143, B264 는 claim 으로 이익을 받음).
7. **청산 목록의 "등"**: 4종 외 프로토콜(예: Liquity 형)은 시그니처를 대조해 확인했다. B252 는 청산이 아니라 상환이었다.

## 한계

- trace 를 쓸 수 없어서 내부 ETH 이동은 블록 단위 잔액 대조로만 본다. 같은 블록에 같은 주소를 쓰는 성공 거래가 많으면 확정할 수 없다(→ unclear 또는 0 가정 + 노트).
- 일반 흐름 시장은 "코드가 있고 토큰 하나를 받고 다른 하나를 준 주소"라는 휴리스틱이다. 여러 풀을 담은 Vault(예: Balancer V3) 안에서만 순환이 끝나면 놓칠 수 있다.
- 이익 수령 주소는 운영자 지갑이라고 추정한 것이다. 같은 봇의 반복 패턴으로 뒷받침했지만 소유를 증명하지는 않는다.
