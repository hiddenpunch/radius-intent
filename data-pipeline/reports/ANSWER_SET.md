# 공개 블록 정답셋 후보 (검증기와 독립 선정)

2026-11-12. 코드: `data-pipeline/collect_answer_set.py` (선정), `data-pipeline/direct_evidence.py --tx-list` (검증기 예측).
주소는 앞 6자·끝 4자, 거래 해시는 앞 10자·끝 4자만 적는다. 전체 해시·주소·원문은 `radius-data/answer_set/` (레포 밖)에 있다.

**라벨은 아직 없다.** 이 문서는 라벨링할 거래를 어떻게 골랐는지와, 같은 거래에 대한 검증기의 예측 분포를 적은 것이다.
예측은 정답이 아니며, 이 숫자로 정밀도·재현율을 말하지 않는다. 라벨이 모이면 예측과 대조한다.

## 1. 목적과 독립성

검증기(`direct_evidence.py`)를 나중에 다른 사람이 만든 라벨로 채점하려면, 채점 대상 거래가 검증기 판단과 무관하게 골라져야 한다.
그래서 선정 스크립트는 검증기의 순환 탐색(`find_cycles`)·7개 근거·상태를 부르지 않는다(테스트가 `find_cycles` 를 지운 채 선정이 돌아가는지 확인한다).
스왑 이벤트 해석만 검증기와 같은 함수(`Verifier.decode_swaps`: 같은 Swap 시그니처, 풀 token0/1·V4 풀 키)를 쓴다. 같은 해석을 써야 "스왑 2개 이상"이 같은 뜻이 된다.

라벨 시트(`label_sheet.csv`)에는 `id, tx_hash, block, basescan_url, label, liquidation, flash_loan, note, labeler` 만 있다.
층(S1/S2)과 검증기 출력은 넣지 않았고, 행 순서도 고정 시드로 섞어 층이 묶여 보이지 않게 했다. 예측은 `predictions.json` 에 따로 둔다.

## 2. 블록 구간

고정 종료 블록 53,182,362 (2026-10-28 02:21 UTC, 직접 근거 검증기와 같은 기준) 이전, 서로 다른 날·시각의 20블록 구간 3개다.

| 구간 | 블록 | 시각 (UTC) | 전체 거래 | Swap 이벤트가 있는 거래 | Swap 로그 2개 이상 | 해석된 스왑 2개 미만이라 제외 | 풀(해석된 스왑 2개 이상) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| W1 | 53,182,343 – 53,182,362 | 2026-10-28 02:20:33 – 02:21:11 | 4,341 | 858 | 110 | 3 | 107 |
| W2 | 53,031,143 – 53,031,162 | 2026-10-24 14:20:33 – 14:21:11 | 5,798 | 1,379 | 158 | 4 | 154 |
| W3 | 52,890,743 – 52,890,762 | 2026-10-21 08:20:33 – 08:21:11 | 3,881 | 564 | 68 | 2 | 66 |
| 합계 | 60블록 | | 14,020 | 2,801 | 336 | 9 | 327 |

구간 크기 정하기: 파일럿(150블록, 다중 스왑 373건)의 "Atomic 후보 4건"은 24건만 살펴본 결과라 블록당 밀도로 쓰기 어렵다.
W1 20블록을 먼저 받아 보니 풀 107건 중 여러 시장을 도는 닫힌 순환이 약 29건(블록당 약 1.5건)이었다. 그래서 20블록 × 3구간이면
닫힌 순환이 약 60~150건 범위에 들어온다고 보고 그대로 정했다. 이 밀도 추정에만 검증기의 순환 탐색을 썼고, 선정 규칙에는 쓰지 않았다.

구간이 각 40초 안팎으로 짧다. 특정 봇 몇 개가 한 구간을 채울 수 있다(예: 한 송신 주소 `0xe315…82e7` → `0xcf77…4e43` 가 표본 22건).
대표성이 필요하면 같은 규칙으로 구간 수를 늘리는 편이 구간을 길게 하는 것보다 낫다.

## 3. 선정 규칙

- 풀: 위 구간의 거래 중 해석된 DEX Swap 이벤트(Uniswap V2·Aerodrome V2·V3 호환·Pancake V3·Uniswap V4)가 2개 이상인 거래.
  `eth_getLogs`(10블록 단위, Swap 시그니처 5개)로 찾는다. 실패 거래는 로그를 남기지 않아 정의상 풀에 들어올 수 없다.
- 층 (스크립트의 `stratum`, 일부러 단순하게 둔 규칙):
  - `S1`: 스왑이 서로 다른 풀 주소 2개 이상을 거치고(V4 는 풀 ID 로 구분), 어떤 토큰이 한 스왑의 입력이자 다른 스왑의 출력이다.
  - `S2`: 풀의 나머지.
- 표본: S1 전체(150건 초과면 시드 20261112 로 150건 무작위), S2 에서 같은 시드로 100건 무작위(100건 미만이면 전체).

이 S1 규칙은 닫힌 순환뿐 아니라 A → B → C 같은 다중 경로 스왑도 포함한다(B 가 입력이자 출력). 그래서 S1 이 닫힌 순환보다 훨씬 크다(아래).
닫힌 순환에 가깝게 좁히려면 "입력 토큰이 모두 어떤 스왑의 출력으로도 나온다" 같은 조건을 더할 수 있으나, 지시받은 규칙을 그대로 두었다.

| 층 | 풀 | 표본 | 가중치(풀/표본) | W1 | W2 | W3 |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | 293 | 150 | 1.953 | 94 | 139 | 60 |
| S2 | 34 | 34 | 1.000 | 13 | 15 | 6 |

표본 184건(`AS001`–`AS184`, 블록 순). 송신 주소 142개, 호출 대상 78개.

## 4. 요청 수 (무료 Alchemy)

| 단계 | 요청 | 메서드별 |
| --- | --- | --- |
| 무료 플랜 확인 | 2 | `eth_getBlockReceipts` 1 (됨, 한 블록 약 2MB라 쓰지 않음), `eth_getBlockByNumber` 1 (됨) |
| 선정 (W1 크기 확인 포함) | 603 | `eth_getBlockByNumber`(전체 거래 포함) 60, `eth_getLogs` 6, `eth_call` 537 (풀 token0/1, V4 풀 키) |
| 검증기 예측 | 530 | `eth_getTransactionReceipt` 189, `eth_getBalance` 134, `eth_call` 125, `eth_getLogs` 82 |
| 합계 | 1,135 | 원문 41MB, `radius-data/answer_set/raw/responses/` |

`--offline` 재실행: `candidates.json`(생성 시각·신규 요청 수 제외)·`label_sheet.csv`·`predictions.json`(생성 시각·신규 요청 수 제외)이 그대로 나왔다.

## 5. 검증기 예측 분포 (라벨 아님)

`direct_evidence.py --tx-list` 로 표본 184건을 판정했다. 주체는 EOA 틀(보낸 EOA + 호출한 컨트랙트 + 로그로 연결된 실행 주소)이고,
블록 단위 네이티브 대사에는 같은 블록에서 그 EOA 가 보낸 다른 거래를 전체 블록 원문에서 찾아 넣는다.

| 층 | 거래 | 아비트라지 검증 | 청산 | LP 회수 | 보류 | 비아비트라지 | 여러 시장 닫힌 순환(검증기 기준) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| S1 | 150 | 19 | 0 | 0 | 89 | 42 | 60 |
| S2 | 34 | 0 | 0 | 0 | 30 | 4 | 0 |
| 합계 | 184 | 19 | 0 | 0 | 119 | 46 | 60 |

- 구간별 검증: W1 2, W2 16, W3 1. 검증 19건은 호출 대상 8개에 퍼져 있고 `0x62b0…c8b7` 이 8건이다. 시작 토큰은 USDC 14, WETH 5.
- S1 의 비아비트라지 42건 중 38건은 "닫힌 순환 없음", 즉 S1 규칙이 잡은 다중 경로 스왑이다. 앞의 `0xe315…82e7` 22건이 모두 여기에 해당한다.
- 보류 119건의 사유(겹침 있음): 해석 못 한 스왑·이벤트 75, 순이익 pending 33, 자금 흐름 pending 31, 가격 근거 pending 25, 미식별 이벤트(alternatives pending) 20.
- S2 에서는 여러 시장 순환이 0건이다(규칙상 예상대로). S2 의 보류 30건은 대부분 해석 못 한 이벤트 때문이다.
- 표본에 청산·LP 회수는 없었다. 플래시론 거래는 1건이고 수수료까지 상환이 맞았다(자금 조달).
- 가중치를 쓰면 풀 327건 기준 "검증" 비율 추정은 S1 19/150 × 293 ≈ 37건이다. 라벨이 없으니 이것은 검증기 판정의 비율일 뿐 아비트라지 비율이 아니다.

예: 검증 `0x7d43ee84…8577` (2구간 V3 순환, 직전 가격 교환비 곱 1.00108), `0x8f5d4906…c11c` (V3·V4 4구간 순환, 1.00339).

## 6. 무작위 300개 주소 (EOA 틀, 주소당 최근 50건)

정답셋과 별개로, v6 의 무작위 300개 주소 전체에 검증기를 돌려 1단계 보고서의 단계가 어떻게 바뀌는지 봤다.
대조 실행과 같은 방식이다: `--plan radius-data/random300/addresses.txt --raw-dir radius-data/random300/review-v3/raw --eoa-only`,
실행 `--n 50`, 같은 종료 블록. 결과는 `radius-data/direct_evidence/random300/` 에 있다.

요청 예산: 실행 전 기존 전송 원문으로 영수증 약 13,300건을 추정했다. Alchemy 공개 CU 표(영수증 15, eth_call 26, eth_getLogs 75,
전송 목록 150 등)로 약 40만 CU, 무료 월 한도(3,000만 CU 가정)의 약 1.3% 라서 n=50 그대로 돌렸다.
실제 신규 요청 17,482건: `eth_getTransactionReceipt` 12,701, `eth_call` 2,803, `eth_getLogs` 832, `eth_getBalance` 710,
`alchemy_getAssetTransfers` 289, `eth_getCode` 147. 수집 시간을 줄이려고 대상 일부를 별도 프로세스로 같은 캐시에 미리 받았고
(보조 프로세스 하나는 같은 응답 파일을 동시에 쓰다 멈췄으나, 캐시 파일은 재실행 때 SHA-256 검사를 모두 통과), 최종 결과는 전체 대상 한 번의 실행으로 만들었다.
`--offline` 을 두 번 더 돌려 신규 요청 0건, `results.json`(생성 시각·신규 요청 수 제외)과 `masked-summary.md` 가 같음을 확인했다.

| 거래 | 아비트라지 검증 | 청산 | LP 회수 | 보류 | 비아비트라지 | 닫힌 순환 | 상환 맞은 플래시론 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 13,251 | 72 | 0 | 0 | 5,084 | 8,095 | 726 | 24 |

주요 사유: 토큰 이동 없음 4,746, 해석 못 한 스왑·이벤트 4,459, 닫힌 순환 없음 2,428, 스왑 없음 852.
검증 72건은 모두 2~3구간 순환이고 시작 토큰은 USDC 48, WETH 24, 플래시론 동반은 0건이다(플래시론 규칙 변경과 무관).
호출 대상으로 보면 `0x5632…937b` 38건, `0xd92a…9f24` 17건, `0x62b0…c8b7` 10건이 대부분이다. 이 컨트랙트들은 여러 EOA 가 함께 쓰며
(`0x5632…`·`0x62b0…` 는 정답셋 표본에도 자주 나온다) 공용 실행 컨트랙트인지 한 운영자의 것인지는 확인하지 못했다.

`build_screen_report.py --direct-evidence radius-data/direct_evidence/random300/results.json` 결과
(`radius-data/random300/deliverables-v7-direct/`, deliverables-v6 는 그대로 둠):

| 단계 | v6 (검증기 없음) | v7-direct |
| --- | --- | --- |
| arbitrage_strong | 0 | 4 |
| arbitrage_episode | 0 | 5 |
| automation_suspect | 132 | 127 |
| pending_data | 61 | 61 |
| insufficient | 107 | 103 |

바뀐 주소 9개:

| 주소 | v6 | v7-direct | 검증 거래 | 자동화 점수 | 검증 거래 예 |
| --- | --- | --- | --- | --- | --- |
| `0xb6cc…8a4b` | automation_suspect | arbitrage_strong | 17 | 2 | `0x10fe9c02…4841` |
| `0xa8be…ffc1` | automation_suspect | arbitrage_strong | 14 | 2 | `0x96f448da…1eb5` |
| `0x0e2a…2f4c` | automation_suspect | arbitrage_strong | 12 | 2 | `0xd58656c2…9862` |
| `0x477f…2ed3` | automation_suspect | arbitrage_strong | 12 | 2 | `0x0671114d…1ff6` |
| `0xf1cd…45c9` | insufficient | arbitrage_episode | 11 | 1 | `0xd4f44073…8119` |
| `0x5072…1381` | insufficient | arbitrage_episode | 2 | 1 | `0x16091882…d6da` |
| `0x87d0…86ee` | insufficient | arbitrage_episode | 2 | 0 | `0x95fd874a…c70a` |
| `0x1b9b…4723` | insufficient | arbitrage_episode | 1 | 1 | `0xebab5976…8728` |
| `0xb4b3…1f9c` | automation_suspect | arbitrage_episode | 1 | 2 | `0x48b0182e…057f` |

- `0x87d0…86ee` 는 DIRECT_EVIDENCE.md 4절 대조 실행에서와 같은 결과다.
- 검증 거래 수가 많은데 `arbitrage_episode` 에 머문 `0xf1cd…45c9` 는 v6 자동화 점수(1)가 기준(2) 미만이기 때문이다. 단계 규칙은 바꾸지 않았다.
- 주소당 최근 50건만 봤고(표본이 50건 미만인 주소 49개), 나머지 291개는 단계가 그대로다. 단계 변화는 검증기 판정을 넣은 결과일 뿐 라벨이 아니다.

## 7. 다음 단계

1. `label_sheet.csv` 를 검증기 결과를 보지 않은 사람이 채운다(라벨 값과 판정 기준은 팀이 정한다. 시트에는 예측이 없다).
2. 라벨이 모이면 `candidates.json` 의 층·가중치로 풀 단위 정밀도·재현율을 계산한다. 같은 운영자(호출 대상)가 여러 건이면 운영자 단위로 묶어 본다.
3. S1 규칙을 닫힌 순환 근사로 좁힐지 결정. 원문이 캐시에 있어 재선정은 추가 요청 없이 되지만, 새로 뽑힌 거래의 검증기 예측에는 영수증 요청이 더 든다.

## 재현

```bash
# 선정 (키는 RADIUS_ENV_FILE 또는 레포 루트 .env). --offline 이면 원문만으로 재계산
RADIUS_ENV_FILE=<원래 체크아웃>/.env python3 data-pipeline/collect_answer_set.py --out radius-data/answer_set
# 검증기 예측 -> radius-data/answer_set/predictions.json
RADIUS_ENV_FILE=... python3 data-pipeline/direct_evidence.py --tx-list radius-data/answer_set/tx_hashes.txt \
  --out radius-data/answer_set --cache radius-data/answer_set/raw
```
