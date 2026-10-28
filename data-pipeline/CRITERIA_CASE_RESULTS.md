# 실제 캐시 사례 v2 적용 결과

이 문서는 `apply_criteria.py`가 JSON 결과와 함께 생성한다. 정답 라벨은 생성하지 않는다.

검증 대기: 아직 확인하거나 계산하지 못함. 해당 없음: 이 사례에 계산을 적용할 수 없음. 숫자 임계값이 없는 근거 검사는 True 여부를 확인한다.

## 비교 요약

| 사례 | 확인된 범위 | 수치 조건 | 최종 검토 상태 |
| --- | --- | --- | --- |
| 8453:transaction:0x21805963904fb65635873a9c6bcd020f1aa850636d325b645fc723251b5298c9 | 멘토 Atomic 구조 확인 · 순수익/전략 검증 대기 | pending | hold |
| 8453:transaction:0x878a4e0fd7e1925867ab9ab3487b6654485846f5e7aafae12975d25783a0c9cd | 멘토 Atomic 구조 확인 · 순수익/전략 검증 대기 | pending | hold |
| 8453:transaction:0xea324fbe9014d515fb584ce161210540a89e04f99d3091663770de16d54e9c5f | 멘토 Atomic 구조 확인 · 순수익/전략 검증 대기 | pending | hold |
| 8453:transaction:0xf9a04848499e516cc9b09fc01e1e9ef05d8f344f2a2421dccf7c9a9b0375284d | 멘토 Atomic 구조 확인 · 순수익/전략 검증 대기 | pending | hold |
| cross_chain:0xddaace7d11713563d0b3ec40897a8715484b69a34ef546a0400fbb6f65b92dd9:0xf97bdad11ec2e641d928a7ff4223b96fba5f579674ec2be748ba0c3764c948fe | 수익원 분해 계산 완료 · 동일 자산 근거 확인 | met | hold |
| 8453:transaction:0x0bfc822b8afbd1c362629dab0f61ad3deb2d69f17e8d42ad71c2cdb8503e34ea | 해석한 스왑은 단방향 · 일반 매매 정답 미확정 | not_met | hold |
| 8453:transaction:0x41bbc45aed07cc1a92d6b5d953f8b9de9c479da6d185e8de1f202701f3993d4a | 해석한 스왑은 단방향 · 일반 매매 정답 미확정 | not_met | hold |

## 8453:transaction:0x21805963904fb65635873a9c6bcd020f1aa850636d325b645fc723251b5298c9

수익원 단위: 0x833589fcd6edb6e08f4c7c32d4f71b54bda02913 raw units · 수량 단위: 0x07b3d902783c3c12b077508c3b5c00113d1291d0 raw units

| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |
| --- | --- | --- | --- | --- | --- |
| 8453 | 0x21805963904fb65635873a9c6bcd020f1aa850636d325b645fc723251b5298c9 | sell | 0x2df380544b88adb3ad0a94100dcc45fd705aae2d | 2.77050975364e+22 | [296] |
| 8453 | 0x21805963904fb65635873a9c6bcd020f1aa850636d325b645fc723251b5298c9 | buy | 0x1ef035205f94c7734827961c438474d089a334a0 | 2.77050975364e+22 | [298] |

| 분해·수량 항목 | 값 |
| --- | --- |
| price_gap_pnl | 검증 대기 |
| time_pnl | 0 |
| execution_pnl | 검증 대기 |
| gross_pnl | 280963 |
| trade_interval_seconds | 0 |
| residual_position_quantity | 0 |
| net_position_change_ratio | 0 |
| matched_net_pnl | 검증 대기 |

| 검사 | 값 | 임계값 | 통과 |
| --- | --- | --- | --- |
| link_window | 0 | <= 300 | 통과 |
| quantity_tolerance | 0 | <= 0.1 | 통과 |
| price_gap_share | 검증 대기 | >= 0.7 | 검증 대기 |
| trade_interval | 0 | <= 300 | 통과 |
| residual_position | 0 | <= 0.03 | 통과 |
| cost_coverage | 검증 대기 | > 검증 대기 | 검증 대기 |
| same_subject | True | True (근거 확인) | 통과 |
| same_asset | True | True (근거 확인) | 통과 |
| opposite_sides_distinct_markets | True | True (근거 확인) | 통과 |
| alternative_explanations_reviewed | 검증 대기 | True (근거 확인) | 검증 대기 |
| cash_flows_reconciled | 검증 대기 | True (근거 확인) | 검증 대기 |

관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.

- Atomic 구조 확인과 최종 순수익 확인은 별개
- 거래 직전 동적 수수료 미확인: v2 수익원 분해 보류
- 가스비 차감 순수익 검증 대기
- 주변 거래 샌드위치 연관성 검증 대기
- 정산 컨트랙트 토큰 증가량은 송신자 지갑의 순수익이 아님

## 8453:transaction:0x878a4e0fd7e1925867ab9ab3487b6654485846f5e7aafae12975d25783a0c9cd

수익원 단위: 0x833589fcd6edb6e08f4c7c32d4f71b54bda02913 raw units · 수량 단위: 0x07b3d902783c3c12b077508c3b5c00113d1291d0 raw units

| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |
| --- | --- | --- | --- | --- | --- |
| 8453 | 0x878a4e0fd7e1925867ab9ab3487b6654485846f5e7aafae12975d25783a0c9cd | buy | 0x1ef035205f94c7734827961c438474d089a334a0 | 9.64766497617e+21 | [489] |
| 8453 | 0x878a4e0fd7e1925867ab9ab3487b6654485846f5e7aafae12975d25783a0c9cd | sell | 0x2df380544b88adb3ad0a94100dcc45fd705aae2d | 9.64766497617e+21 | [490] |

| 분해·수량 항목 | 값 |
| --- | --- |
| price_gap_pnl | 검증 대기 |
| time_pnl | 0 |
| execution_pnl | 검증 대기 |
| gross_pnl | 9337 |
| trade_interval_seconds | 0 |
| residual_position_quantity | 0 |
| net_position_change_ratio | 0 |
| matched_net_pnl | 검증 대기 |

| 검사 | 값 | 임계값 | 통과 |
| --- | --- | --- | --- |
| link_window | 0 | <= 300 | 통과 |
| quantity_tolerance | 0 | <= 0.1 | 통과 |
| price_gap_share | 검증 대기 | >= 0.7 | 검증 대기 |
| trade_interval | 0 | <= 300 | 통과 |
| residual_position | 0 | <= 0.03 | 통과 |
| cost_coverage | 검증 대기 | > 검증 대기 | 검증 대기 |
| same_subject | True | True (근거 확인) | 통과 |
| same_asset | True | True (근거 확인) | 통과 |
| opposite_sides_distinct_markets | True | True (근거 확인) | 통과 |
| alternative_explanations_reviewed | 검증 대기 | True (근거 확인) | 검증 대기 |
| cash_flows_reconciled | 검증 대기 | True (근거 확인) | 검증 대기 |

관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.

- Atomic 구조 확인과 최종 순수익 확인은 별개
- 거래 직전 동적 수수료 미확인: v2 수익원 분해 보류
- 가스비 차감 순수익 검증 대기
- 주변 거래 샌드위치 연관성 검증 대기
- 정산 컨트랙트 토큰 증가량은 송신자 지갑의 순수익이 아님

## 8453:transaction:0xea324fbe9014d515fb584ce161210540a89e04f99d3091663770de16d54e9c5f

수익원 단위: 0x833589fcd6edb6e08f4c7c32d4f71b54bda02913 raw units · 수량 단위: 0x07b3d902783c3c12b077508c3b5c00113d1291d0 raw units

| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |
| --- | --- | --- | --- | --- | --- |
| 8453 | 0xea324fbe9014d515fb584ce161210540a89e04f99d3091663770de16d54e9c5f | sell | 0x2df380544b88adb3ad0a94100dcc45fd705aae2d | 2.59995827016e+22 | [823] |
| 8453 | 0xea324fbe9014d515fb584ce161210540a89e04f99d3091663770de16d54e9c5f | buy | 0x1ef035205f94c7734827961c438474d089a334a0 | 2.59995827016e+22 | [825] |

| 분해·수량 항목 | 값 |
| --- | --- |
| price_gap_pnl | 검증 대기 |
| time_pnl | 0 |
| execution_pnl | 검증 대기 |
| gross_pnl | 179298 |
| trade_interval_seconds | 0 |
| residual_position_quantity | 0 |
| net_position_change_ratio | 0 |
| matched_net_pnl | 검증 대기 |

| 검사 | 값 | 임계값 | 통과 |
| --- | --- | --- | --- |
| link_window | 0 | <= 300 | 통과 |
| quantity_tolerance | 0 | <= 0.1 | 통과 |
| price_gap_share | 검증 대기 | >= 0.7 | 검증 대기 |
| trade_interval | 0 | <= 300 | 통과 |
| residual_position | 0 | <= 0.03 | 통과 |
| cost_coverage | 검증 대기 | > 검증 대기 | 검증 대기 |
| same_subject | True | True (근거 확인) | 통과 |
| same_asset | True | True (근거 확인) | 통과 |
| opposite_sides_distinct_markets | True | True (근거 확인) | 통과 |
| alternative_explanations_reviewed | 검증 대기 | True (근거 확인) | 검증 대기 |
| cash_flows_reconciled | 검증 대기 | True (근거 확인) | 검증 대기 |

관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.

- Atomic 구조 확인과 최종 순수익 확인은 별개
- 거래 직전 동적 수수료 미확인: v2 수익원 분해 보류
- 가스비 차감 순수익 검증 대기
- 주변 거래 샌드위치 연관성 검증 대기
- 정산 컨트랙트 토큰 증가량은 송신자 지갑의 순수익이 아님

## 8453:transaction:0xf9a04848499e516cc9b09fc01e1e9ef05d8f344f2a2421dccf7c9a9b0375284d

수익원 단위: 0x833589fcd6edb6e08f4c7c32d4f71b54bda02913 raw units · 수량 단위: 0x9126236476efba9ad8ab77855c60eb5bf37586eb raw units

| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |
| --- | --- | --- | --- | --- | --- |
| 8453 | 0xf9a04848499e516cc9b09fc01e1e9ef05d8f344f2a2421dccf7c9a9b0375284d | buy | 0x3c4384f3664b37a3cb5a5cb3452b4b4a3aa1256f | 4.34515926541e+20 | [328] |
| 8453 | 0xf9a04848499e516cc9b09fc01e1e9ef05d8f344f2a2421dccf7c9a9b0375284d | sell | 0x5a7b4970b2610aee4776a6944d9f2171ee6060b0 | 4.34515926541e+20 | [329] |

| 분해·수량 항목 | 값 |
| --- | --- |
| price_gap_pnl | 검증 대기 |
| time_pnl | 0 |
| execution_pnl | 검증 대기 |
| gross_pnl | 10315 |
| trade_interval_seconds | 0 |
| residual_position_quantity | 0 |
| net_position_change_ratio | 0 |
| matched_net_pnl | 검증 대기 |

| 검사 | 값 | 임계값 | 통과 |
| --- | --- | --- | --- |
| link_window | 0 | <= 300 | 통과 |
| quantity_tolerance | 0 | <= 0.1 | 통과 |
| price_gap_share | 검증 대기 | >= 0.7 | 검증 대기 |
| trade_interval | 0 | <= 300 | 통과 |
| residual_position | 0 | <= 0.03 | 통과 |
| cost_coverage | 검증 대기 | > 검증 대기 | 검증 대기 |
| same_subject | True | True (근거 확인) | 통과 |
| same_asset | True | True (근거 확인) | 통과 |
| opposite_sides_distinct_markets | True | True (근거 확인) | 통과 |
| alternative_explanations_reviewed | 검증 대기 | True (근거 확인) | 검증 대기 |
| cash_flows_reconciled | 검증 대기 | True (근거 확인) | 검증 대기 |

관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.

- Atomic 구조 확인과 최종 순수익 확인은 별개
- 거래 직전 동적 수수료 미확인: v2 수익원 분해 보류
- 가스비 차감 순수익 검증 대기
- 주변 거래 샌드위치 연관성 검증 대기
- 정산 컨트랙트 토큰 증가량은 송신자 지갑의 순수익이 아님

## cross_chain:0xddaace7d11713563d0b3ec40897a8715484b69a34ef546a0400fbb6f65b92dd9:0xf97bdad11ec2e641d928a7ff4223b96fba5f579674ec2be748ba0c3764c948fe

수익원 단위: ETH · 수량 단위: POKT

| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |
| --- | --- | --- | --- | --- | --- |
| 1 | 0xddaace7d11713563d0b3ec40897a8715484b69a34ef546a0400fbb6f65b92dd9 | buy | eth:wpokt-weth:univ2 | 2434.64389 | [1087, 1086] |
| 1 | 0xddaace7d11713563d0b3ec40897a8715484b69a34ef546a0400fbb6f65b92dd9 | buy | eth:wpokt-usdt:univ4 | 12768.409252 | [1096, 1090] |
| 8453 | 0xf97bdad11ec2e641d928a7ff4223b96fba5f579674ec2be748ba0c3764c948fe | sell | base:weth-pokt:univ3 | 15203 | [385, 384] |

| 분해·수량 항목 | 값 |
| --- | --- |
| price_gap_pnl | 0.00183554645393 |
| time_pnl | 0 |
| execution_pnl | -0.000945008524781 |
| gross_pnl | 0.000890537929147 |
| trade_interval_seconds | 16 |
| residual_position_quantity | 0.053142 |
| net_position_change_ratio | 0.00000349548209190 |
| matched_net_pnl | 0.000802897886956 |

| 검사 | 값 | 임계값 | 통과 |
| --- | --- | --- | --- |
| link_window | 16 | <= 300 | 통과 |
| quantity_tolerance | 0.00000349548209190 | <= 0.1 | 통과 |
| price_gap_share | 1 | >= 0.7 | 통과 |
| trade_interval | 16 | <= 300 | 통과 |
| residual_position | 0.00000349548209190 | <= 0.03 | 통과 |
| cost_coverage | 0.00183554645393 | > 0.00103264856697 | 통과 |
| same_subject | True | True (근거 확인) | 통과 |
| same_asset | True | True (근거 확인) | 통과 |
| opposite_sides_distinct_markets | True | True (근거 확인) | 통과 |
| alternative_explanations_reviewed | 검증 대기 | True (근거 확인) | 검증 대기 |
| cash_flows_reconciled | True | True (근거 확인) | 통과 |
| candidate_link | True | True (근거 확인) | 통과 |

관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.

- WPOKT–Ethereum POKT–Base POKT 변환 관계 확인: Lockbox 1:1 및 VAA·소각/발행 대조
- Lockbox 소스는 Sourcify 부분 일치 검증이며 당시 런타임 코드·설정을 대조함; 독립 재컴파일 및 VAA 서명 재검증은 하지 않음
- xPOKT·어댑터는 업그레이드 가능한 프록시: 구현 주소·코드는 기록한 블록 종료 시점 관측이며 현재 구현이나 구간 전체 무변경을 보증하지 않음
- 9/28 브리지·9/29 입금은 자산 관계의 근거이며 9/26 매도의 직접 자금 유입 근거가 아님
- 후보 비교는 제보된 매수 2건·매도 1건 범위이며 7일 전체 탐색 재현은 아님
- Base 매도 직전 잔고 78,056.003271 POKT, 매수~매도 사이 유입 0건: 기존 재고로 매도(잔고 관측)
- 두 거래를 하나의 전략으로 연결한 것은 추정
- V4 매수 ETH 원가는 WETH→USDT 경유 경로 전체에 배분
- marginal price after LP fees; size impact is left to the execution component
- USDT quotes are converted at the WETH/USDT mid; that hop's fee is not added
- same-block transactions before the trade are not replayed
- v4 currencies are not re-derived from the pool id on chain

## 8453:transaction:0x0bfc822b8afbd1c362629dab0f61ad3deb2d69f17e8d42ad71c2cdb8503e34ea

수익원 단위: 해당 없음 (왕복 매칭 수량 0) · 수량 단위: 0x833589fcd6edb6e08f4c7c32d4f71b54bda02913 raw units

| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |
| --- | --- | --- | --- | --- | --- |
| 8453 | 0x0bfc822b8afbd1c362629dab0f61ad3deb2d69f17e8d42ad71c2cdb8503e34ea | sell | 0x4e392fbfe4d0557c82d2f97f02ec39daa31516dd | 75404734 | [838] |
| 8453 | 0x0bfc822b8afbd1c362629dab0f61ad3deb2d69f17e8d42ad71c2cdb8503e34ea | sell | 0xd0b53d9277642d899df5c87a3966a349a798f224 | 181504688 | [841] |

| 분해·수량 항목 | 값 |
| --- | --- |
| price_gap_pnl | 해당 없음 (왕복 매칭 수량 0) |
| time_pnl | 해당 없음 (왕복 매칭 수량 0) |
| execution_pnl | 해당 없음 (왕복 매칭 수량 0) |
| gross_pnl | 해당 없음 (왕복 매칭 수량 0) |
| trade_interval_seconds | 0 |
| residual_position_quantity | -256909422 |
| net_position_change_ratio | -1 |
| matched_net_pnl | 해당 없음 (왕복 매칭 수량 0) |

| 검사 | 값 | 임계값 | 통과 |
| --- | --- | --- | --- |
| link_window | 0 | <= 300 | 통과 |
| quantity_tolerance | 1 | <= 0.1 | 미충족 |
| price_gap_share | 해당 없음 (왕복 매칭 수량 0) | — | 해당 없음 |
| trade_interval | 0 | <= 300 | 통과 |
| residual_position | 1 | <= 0.03 | 미충족 |
| cost_coverage | 해당 없음 (왕복 매칭 수량 0) | — | 해당 없음 |
| same_subject | True | True (근거 확인) | 통과 |
| same_asset | True | True (근거 확인) | 통과 |
| opposite_sides_distinct_markets | False | True (근거 확인) | 미충족 |
| alternative_explanations_reviewed | 검증 대기 | True (근거 확인) | 검증 대기 |
| cash_flows_reconciled | 검증 대기 | True (근거 확인) | 검증 대기 |

관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.

- 해석한 스왑은 같은 방향의 분할 매도이며 반대 매수 다리가 없음
- 매칭된 왕복 수량이 없어 수익원 분해는 해당 없음
- 미지원 이벤트·관측 범위 밖 거래가 있어 일반 매매 정답은 보류
- 잔여 수량은 해석한 스왑 범위의 수량이며 지갑 전체 잔고가 아님

## 8453:transaction:0x41bbc45aed07cc1a92d6b5d953f8b9de9c479da6d185e8de1f202701f3993d4a

수익원 단위: 해당 없음 (왕복 매칭 수량 0) · 수량 단위: 0xbaa5cc21fd487b8fcc2f632f3f4e8d37262a0842 raw units

| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |
| --- | --- | --- | --- | --- | --- |
| 8453 | 0x41bbc45aed07cc1a92d6b5d953f8b9de9c479da6d185e8de1f202701f3993d4a | sell | 0x2f42df4af5312b492e9d7f7b2110d9c7bf2d9e4f | 2.00459410768e+20 | [348] |
| 8453 | 0x41bbc45aed07cc1a92d6b5d953f8b9de9c479da6d185e8de1f202701f3993d4a | sell | 0xb5f0b4ae66c14f7efaa9aa1468e8fc536a3e288c | 2.14171246608e+20 | [351] |

| 분해·수량 항목 | 값 |
| --- | --- |
| price_gap_pnl | 해당 없음 (왕복 매칭 수량 0) |
| time_pnl | 해당 없음 (왕복 매칭 수량 0) |
| execution_pnl | 해당 없음 (왕복 매칭 수량 0) |
| gross_pnl | 해당 없음 (왕복 매칭 수량 0) |
| trade_interval_seconds | 0 |
| residual_position_quantity | -4.14630657376e+20 |
| net_position_change_ratio | -1 |
| matched_net_pnl | 해당 없음 (왕복 매칭 수량 0) |

| 검사 | 값 | 임계값 | 통과 |
| --- | --- | --- | --- |
| link_window | 0 | <= 300 | 통과 |
| quantity_tolerance | 1 | <= 0.1 | 미충족 |
| price_gap_share | 해당 없음 (왕복 매칭 수량 0) | — | 해당 없음 |
| trade_interval | 0 | <= 300 | 통과 |
| residual_position | 1 | <= 0.03 | 미충족 |
| cost_coverage | 해당 없음 (왕복 매칭 수량 0) | — | 해당 없음 |
| same_subject | True | True (근거 확인) | 통과 |
| same_asset | True | True (근거 확인) | 통과 |
| opposite_sides_distinct_markets | False | True (근거 확인) | 미충족 |
| alternative_explanations_reviewed | 검증 대기 | True (근거 확인) | 검증 대기 |
| cash_flows_reconciled | 검증 대기 | True (근거 확인) | 검증 대기 |

관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.

- 해석한 스왑은 같은 방향의 분할 매도이며 반대 매수 다리가 없음
- 매칭된 왕복 수량이 없어 수익원 분해는 해당 없음
- 미지원 이벤트·관측 범위 밖 거래가 있어 일반 매매 정답은 보류
- 잔여 수량은 해석한 스왑 범위의 수량이며 지갑 전체 잔고가 아님
