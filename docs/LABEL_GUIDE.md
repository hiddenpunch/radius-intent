# 정답 라벨 작성 기준

거래 하나를 보고 "이 거래가 한 거래 안에서 끝나는 아비트라지인가"를 판정한다.
검증기 결과는 보지 않는다. 라벨은 검증기를 채점하는 기준이므로, 검증기와 따로 판정해야 의미가 있다.

## 라벨 값

| label | 뜻 |
| --- | --- |
| `arbitrage` | 아래 네 조건을 모두 확인했다 |
| `not_arbitrage` | 네 조건 중 하나가 분명히 아니다 |
| `liquidation` | 청산 이벤트(Aave `LiquidationCall`, Morpho `Liquidate`, Compound 계열 `LiquidateBorrow` 등)가 있다 |
| `lp_redemption` | 시작 토큰이 스왑이 아니라 유동성 회수(LP 소각, V3 `Burn`+`Collect`)를 거쳐 돌아온다 |
| `unclear` | 원문만으로 판단할 수 없다. 이유를 `note` 에 쓴다 |

`liquidation`, `flash_loan` 열은 라벨과 따로 표시한다(있으면 1, 없으면 0).

## `arbitrage` 의 네 조건

1. 거래가 성공했다 (status 1).
2. 같은 토큰에서 출발해 같은 토큰으로 돌아오는 스왑 경로가 있고, 그 경로가 서로 다른 풀을 2개 이상 지난다.
3. 거래를 보낸 쪽(보낸 EOA, 호출된 컨트랙트, 그 거래에서만 쓰인 실행 주소)이 출발 토큰을 더 많이 돌려받았고, 다른 토큰은 남지 않았다.
4. 그 순증가가 가스비(L2 실행비 + L1 데이터비)보다 크다. 출발 토큰이 ETH/WETH 가 아니면 같은 블록 직전 가격으로 ETH 로 환산한다.

플래시론은 자금을 빌린 것일 뿐이다. 수수료까지 갚았으면 판정에 영향을 주지 않는다.

## 판정 순서

1. Basescan 에서 거래를 연다 (`basescan_url`).
2. 실패 거래면 `not_arbitrage`.
3. 로그에 청산 이벤트가 있으면 `liquidation`.
4. 토큰 이동(Token Transfers)을 순서대로 따라가며 출발 토큰이 돌아오는지 본다.
   - 돌아오지 않으면 `not_arbitrage`.
   - 유동성 회수로 돌아오면 `lp_redemption`.
5. 보낸 쪽의 출발 토큰 순증가와 가스비를 비교한다.
6. 확신이 없으면 `unclear` 로 두고 이유를 쓴다. 추측으로 `arbitrage` 를 붙이지 않는다.
