# 피드백 반영 실행 기준과 재현 방법

## 실행

프로젝트 루트에서 실행한다. Python 표준 라이브러리와 Node만 필요하며 API/LLM 호출은 하지 않는다.

```bash
python3 llm-baseline/audit_pipeline.py
python3 llm-baseline/audit_package.py --package ../../data/base-sampling-package
python3 -m unittest discover -s llm-baseline -p 'test_audit.py'
```

회사 원본은 주어진 외부 경로에서 읽는다. 생성 결과 `llm-baseline/audit-output/`은 git에서 제외한다. 원본 패키지를 복사하거나 공개 사이트에 포함하지 않는다. 공개 데이터 감사와 회사 패키지 감사는 관찰 기간·증거 수준이 달라 별도 결과로 보관한다.

- `summary.json`: 공개 이력의 후보 수, 검토 대기 수, 평가 가능 여부, 입력/규칙 해시.
- `candidates.json`: 입금→매수→브리지 후보 및 누락 증거. 아비트라지 확정 라벨 아님.
- `native_transfers.json`: 공개 이력의 성공한 최상위 ETH 전송. 토큰 상대 주소는 기존 형식에서 소실되어 추정하지 않음.
- `window_audit.json`: 동일 이력을 마지막 1·7·30일로 절단한 결과. 끝점은 각 주소의 마지막 관측 거래.
- `claim_review_queue.json`: 기존 LLM 주장, 인용된 실제 입력, 해시 실재 여부, 의미 검토 대기 상태.
- `expansion_queue.json`: 관측된 ETH 상대 주소의 후속 수집 후보. 거래 수순이며 운영자 확률순이 아님.
- `package/`: 원본의 재고 왕복 후보, 5개 거래 재계산/대조, 상세 거래 자금 이동 그래프와 브리지 검토 목록.

`audit_package.py`의 재고 왕복 탐지는 POKT/USDC의 계약 주소와 정수 원시 수량을 사용한다. 매도부터 시작해 USDC가 정확히 닫히는 최소 비중첩 구간을 찾는다. 두 자산 중 한쪽만 이동하면 구간을 끊는다. 다른 자산·부분 재고·미종결 구간까지 탐지하는 범용 알고리즘은 아니다. 상세 그래프는 선택된 상세 거래에 한정된다.

## 판정 단위와 증거 기준

주소의 영구적 신분 대신 `거래 → 에피소드 → 주소/기간 → 운영주체 가설`을 분리한다. 하나의 에피소드에 여러 거래가 있을 수 있다. 주소 수·거래 수·독립 에피소드 수를 혼용하지 않는다.

| 판단 | 필요한 증거 | 부족할 때 |
|---|---|---|
| 시장 간 아비트라지 구조 | 동일 경제적 자산의 양방향 거래, 시장/풀 식별, 대응 시간/수량, 실행 당시 시장 간 가격 차이 | 미검증 후보 |
| 원자적 차익거래 | 같은 거래의 닫힌 실행 경로, 대출 상환 포함 자산 변화, 풀별 실행 근거 | 단순 다중 홉 스왑과 구분 보류 |
| 전송 후 매도 | 브리지 메시지와 목적지 수령 매칭, 수령 이후 매도, 자산/수량 연결 | 브리지 목적 불명 |
| 재고 리밸런싱 | 각 시장의 사전 재고, 브리지 완료 전 대응 매수·매도, 이후 재고 보충 | 시간만으로 추정하지 않음 |
| 실제 수익성 | 양쪽 체인·연결 지갑의 재고/외부 입출금 조정, 비용, 동일 기준시각 평가 | 순이익 null |
| 동일 운영주체 | 독립적 소유 증거 또는 검토된 다중 근거와 반례 | 관측 전송과 별도 가설 |

가격은 풀별 실제 체결 수량과 당시 풀 상태를 우선 사용한다. 토큰의 전역 USD 가격 하나는 환산 보조 자료이며 두 시장의 실행 가능 가격 차이를 증명하지 못한다. 풀의 가격 영향·수수료 때문에 가격과 실수령액을 구분해야 한다. [Uniswap swaps](https://developers.uniswap.org/docs/get-started/concepts/traders/swaps), [용어 정의](https://developers.uniswap.org/docs/get-started/concepts/glossary).

수익은 외부 입출금을 조정한 전체 자산 변화로 계산한다. 실제 수령액에 반영된 풀 수수료·가격 영향을 다시 차감하지 않는다. ETH 변화에 포함된 가스를 다시 빼지 않는다. 브리지 견적 수령액과 실제 목적지 수령액을 구분한다. CEX 대응 거래는 온체인 전송만으로 확인할 수 없으므로 체결 내역이 필요하다.

## 주소 확장 실행 규칙

1. 시드 3개 주소의 기간·페이지 제한·끝 페이지 여부를 확인한다. 체인, 거래 해시, log index/trace frame, 자산 계약, 정수 수량, 성공 여부, 시간/블록, 원문 출처를 유지한다.
2. 1홉의 실제 송수신과 브리지 메시지를 수집한다. 토큰 `Transfer` 수신자는 거래 `to` 컨트랙트와 다를 수 있다. [Blockscout API 스키마](https://github.com/blockscout/blockscout-api-v2-swagger/blob/main/swagger.yaml).
3. 반복 자금 공급·실행·반환 관계 후보부터 2홉을 검토한다. 거래소·라우터·풀·브리지 등 공유 서비스에서 무차별 확장하지 않는다. 이번 코드는 저장된 이력과 상세 거래의 그래프 및 다음 수집 목록까지 구현했다. 추가 네트워크 수집과 목적지 체인 해석은 미구현이다.
4. 내부 이동은 운영주체가 검증된 범위에서만 합산 시 상계한다. 연결만으로 수익 회수나 공동 소유라고 표시하지 않는다. 순환/중복은 chain+hash+log/frame 기준으로 제거한다.

## 필요한 데이터 규모: 계획용 시작값

아래 값은 성능을 보장하는 표본 수가 아니라 파일럿 후 학습곡선으로 조정할 요청 범위다. 검증 가능한 라벨을 가진 에피소드 수가 우선이며 거래 수는 그 결과다. 독립 운영주체가 불명확하면 주소군을 잠정 그룹으로 묶고 독립성 한계를 기록한다.

| 패턴 | 첫 파일럿: 독립 주체/주소 예상 | 검토 양성 + 어려운 음성 에피소드 | 기간·필수 근거 |
|---|---|---|---|
| 원자적/동일 체인 차익거래 | 10~20 / 20~60 | 각 100~200 | 30일, 풀별 swap/trace, 가스·대출 상환 |
| 체인 간 차익거래 | 10~20 / 30~100 | 각 100~200 | 양쪽 체인 30~60일, 브리지 매칭, 대응 거래/재고 |
| 매도·재매수/리밸런싱 | 10~20 / 30~100 | 각 100~200 | 30~60일, 전후 잔액, 일반 매매와 구분 라벨 |
| 자금 공급·중계·회수 | 10~20 / 30~100 | 각 100~200 | 30~60일, 1~2홉 흐름, 서비스 역할 검증 |

주체와 주소는 패턴 간 중복될 수 있어 단순 합산하지 않는다. 사건 앞뒤 24~72시간을 초기 버퍼로 요청하고, 미종결 브리지/재고가 있으면 종료 시점까지 늘린다. 전체 요청량은 `에피소드 수 × 에피소드당 거래 수 + 주변 기간 전체 이력`으로 산정한다. 거래당 로그/trace 건수도 별도로 견적한다.

지도학습 파일럿은 분류당 검토된 양성 300~500개와 혼동 음성 300~500개, 독립 주체 20~30개 이상부터 시도한다. 유효 표본 수는 거래 반복량보다 주체 다양성에 제한된다. 보류된 미확인 후보를 음성으로 넣지 않는다.

평가용 양성 100개에서 recall 0.9라면 독립 베르누이 근사 표준오차 기준 95% 오차폭은 약 ±5.9%p (`1.96*sqrt(.9*.1/100)`). ±5%p 목표는 약 139개, 최악의 비율 0.5에서는 약 385개가 필요하다. precision에는 별도의 예측 양성 검토 표본이 필요하다. 이는 계획용 근사이며 동일 주체 반복 사건의 상관을 반영하지 않는다. 최종 보고는 주체별 재표집 신뢰구간과 주체 수를 함께 제시한다.

## 검증과 오판 분석

`audit_pipeline.py --reviews <JSON 배열>`로 외부 검토 라벨을 받아 TP/FP/FN/TN과 이유를 산출한다. 각 항목은 `case_id`, `label`(positive/negative/unknown), `reviewer`, `evidence_tx_hashes`, `reason`을 갖는다. case_id는 `8453:소문자주소:종료브리지해시`다. 탐지하지 못한 외부 검토 사례도 입력해야 FN을 셀 수 있다. 이 평가는 입금→매수→브리지 구조 후보 검출기에 한정된다. 재고 왕복 에피소드 평가는 별도다.

후보만 검토하면 recall을 계산할 수 없다. 후보 전체 또는 무작위 표본과 함께 탐지하지 않은 시간 구간도 검토한다. 기간 전체를 라벨링하지 않은 결과는 검토 표본 성능으로만 표시한다. 검토자는 원문 거래를 확인하고 불일치는 재심한다.

오류 원인 코드는 `same_market_timing`, `missing_counter_leg`, `inventory_rebalance`, `symbol_collision`, `window_boundary`, `missing_trace`, `service_hub`, `fee_omission`, `unsupported_llm_inference`, `detector_scope`로 시작한다. 원인 확정 전에는 미검증으로 둔다.

해시 존재는 의미 타당성이 아니다. LLM 주장마다 관측 숫자와 해석을 분리하여 supported/partial/unsupported/unknown으로 검토한다. 3회 일관성·규칙 일치는 보조 지표다. 기존 결과는 구 프롬프트 산출물이다. 재실행 시 새 폴더를 사용한다:

```bash
python3 llm-baseline/run_llm.py --runs 3 --output-dir llm-baseline/audit-output/llm-v2 B1
```

이번 실행에서는 새 LLM 호출은 하지 않았다. A1/B1의 미검증 차익거래 라벨은 기존 참조 점수 계산 대상에서 제외했다. 나머지 참조 일치도 독립 검증 정확도가 아니다.

## AI 패턴 설계와 다음 단계

| 기법 | 해결할 문제 | 입력·출력과 판단 기준 |
|---|---|---|
| 규칙 | 관측 가능한 거래 구조 후보 생성 | 자산 방향·경로·브리지·종결 조건. 빠른 반복은 보조값 |
| LLM | 근거 요약과 대안 가설 제시 | 완결 에피소드와 주변 거래 입력. 주장별 원문 근거 필수, 정답 생성 금지 |
| 군집 | 유사 행동 집단 발견 | 주소×고정 기간의 스왑/브리지 비중, 거래 간격 분포, 상대 집중도, 자산 경로, 재고 회전. 결측 플래그/로그 스케일, 크기와 행동을 분리. 군집명은 사례 검토 후 부여 |
| 이상 탐지 | 검토 우선순위 산정 | 같은 역할·기간 집단 내 신규 경로, 급격한 금액/빈도/목적지 변화. 상위 1~5% 후보부터 검토, 이상 점수를 범죄/아비트라지 확률로 표시하지 않음 |
| LightGBM | 검증된 에피소드의 구조 분류 | atomic/cross-market/inventory-rebalance/ordinary-trade/service-relay 등 검토된 클래스를 다중 또는 계층 분류. 수익성은 별도 목표, unknown은 보류 |

학습/검증/평가는 운영주체 그룹을 분리하고 시간순으로 나눈다. 같은 주체의 연결 주소·겹치는 구간·동일 거래가 분할을 넘지 않도록 한다. 전처리도 학습 데이터에서만 적합한다. 미래 비용/종결 정보를 사용한 회고 분석과 실시간 예측을 구분한다. 기준선 대비 class별 precision/recall, PR 지표, 보류율, 근거 지지율을 확인한다.

현재 회사 표본에는 검증 행위 라벨이 없어 LightGBM을 학습하지 않았다. 주소 3개의 군집을 일반 패턴으로 해석하는 것도 보류한다. 우선 원문 검토와 목적지 대응 거래를 확보하고, 위 파일럿 규모로 늘린 뒤 군집/이상 후보의 검토 효율과 지도학습 학습곡선을 측정한다.

## 재실행 비교 도구

```bash
python3 llm-baseline/run_llm.py --runs 3 --output-dir llm-baseline/audit-output/llm-v2-20261015 A1 B1 C1 C2
python3 llm-baseline/compare_rerun.py llm-baseline/audit-output/llm-v2-20261015
```

비교 폴더의 `manifest.json`에는 대상 ID와 requested_runs_per_pack을 기록한다.
실행기는 지원 CLI 옵션을 확인하며 구버전에서는 출력 스키마를 프롬프트에 전달하고 로컬에서 검증한다. 구버전에는 세션 저장 비활성화 옵션이 없을 수 있다. 원시 CLI 응답은 결과 폴더의 raw/에 보존한다. 오류 시 즉시 중단하며, 같은 명령을 재실행하면 저장된 결과를 건너뛴다. 형식 오류 후 재시도는 별도 기록해야 한다.

`comparison.json`은 이전/새 라벨 분포와 3회 일관성을 비교하고, `claim_review_queue.json`은 새 인용 해시와 근거를 대조한다. `semantic_review.json`에 기록하는 assistant 검토는 독립 정답 라벨이 아니다. 과거 모델 버전이 고정되어 있지 않으면 프롬프트의 인과적 개선 효과로 해석하지 않는다.

## LLM 판단 검증 단계 (evidence gate v1)

```bash
# API 호출 없이 기존 응답 12개 검사. 원래 응답은 변경하지 않는다.
python3 llm-baseline/evidence_gate.py llm-baseline/audit-output/llm-v2-20261015

# 선택한 자연어 주장을 검토자가 구조화한 경우 추가 대조
python3 llm-baseline/evidence_gate.py llm-baseline/audit-output/llm-v2-20261015 \
  --assertions llm-baseline/audit-output/llm-v2-20261015/review_assertions.json \
  --out llm-baseline/audit-output/llm-v2-20261015/gated-reviewed

python3 -m unittest discover -s llm-baseline -p 'test_*.py'
```

`evidence_gate.py`는 원시 라벨과 별도로 `decision.label`, `decision.status`를 만든다. 이후 표시나 자동 판단에는 이 decision을 사용한다. `output.label`과 LLM confidence는 원래 가설이며 검증된 결과가 아니다. 기존 사이트 서버에는 아직 이 검증기가 연결되지 않았다. 현재 적용 범위는 llm-baseline 실행·저장 결과·비교 도구다.

검사 항목:

- 입력 묶음 SHA-256 대조(저장 결과 일괄 검사), 인용 해시 형식/존재, 중복 거래의 모호성, 거래 주장에 인용 누락 여부.
- 실패 거래를 인용했는지 기록한다. 실패 원인을 설명하는 올바른 인용도 있으므로 실패 해시라는 이유만으로 주장을 거짓 처리하지 않는다.
- 명시적 구조화 주장에 대해서만 시간 순서, 특징값, 거래 status/method/direction/counterparty_address를 대조한다. 인용 배열의 나열 순서를 시간 순서 주장이라고 가정하지 않는다. 같은 타임스탬프는 블록 내 위치가 없어 순서 미검증이다.
- 아비트라지·마켓메이킹·도난/탈취·사람/자동화 등의 라벨별 요구 근거를 출력한다. LLM 자신이 쓴 verified=true나 confidence는 증거로 인정하지 않는다.

기존 근거 묶음은 샘플 거래/통계 중심이다. 대응 시장·브리지 도착·소유관계·비인가 출금·독립된 운영 방식 검증을 표현하는 증거 규격이 없다. **v1에서는 이 형식으로부터 역할 라벨을 확정하는 경로를 열지 않는다.** 그러므로 현재 12개 역할 판정은 모두 미검증이다. 이는 모두 오답이라는 판정도, 분류 성능 개선의 증명도 아니다. 원래 insufficient_evidence이고 검사 문제가 없으면 abstained로 기록한다. 순이익도 완전한 재고/비용 검증이 없어 null이다.

구조화 주장의 예:

```json
{
  "type": "feature_equals",
  "tx_hashes": [],
  "field": "outgoing",
  "expected": "39"
}
```

`feature_equals`의 expected는 JSON으로 해석되는 문자열이다. `time_order`에는 주장한 순서대로 tx_hashes를 넣는다. `tx_field_equals`는 해시 하나와 필드 및 문자열 값을 비교한다. 모든 거래 참조는 해당 evidence 항목의 인용 집합에 포함돼야 한다. 체크 통과는 입력 안의 해당 사실이 맞다는 뜻이며 자유 서술 전체나 역할 판정이 맞다는 뜻은 아니다.

새 run_llm.py 실행은 evidence.checks를 선택적으로 요청하고 검증 결과를 validation에 함께 저장한다. 기존 응답은 checks가 없어 숫자·시간에 대한 자유 문장을 자동으로 해석할 수 없다. `--assertions`는 `{run_id: {evidence_index: [체크...]}}` 형식의 검토자 전사이며 출력에 reviewer_transcription으로 구분한다. 이번에 선택한 5개 전사 중 숫자 일치 2개, 시간 역전 2개와 거래 건수 불일치 1개를 재현했다. 전사 과정은 assistant가 수행했으며 독립 사람 라벨이 아니다.

목적지/피해 등 실제 증거가 확보되면 별도의 출처·범위·검증 절차가 있는 증거 규격과 승인 조건을 구현해야 한다. 단순한 boolean 추가로 역할 제한을 해제하지 않는다.

## 브리지 도착 추적 단계 (bridge trace v1)

```bash
# 공개 탐색기/브리지 API와 읽기 전용 RPC만 호출한다. 응답 원문은 저장 후 재사용한다.
python3 llm-baseline/collect_bridge_evidence.py --package ../../data/base-sampling-package
# 네트워크 호출 없이 저장된 근거만으로 출발-도착 연결을 검증한다.
python3 llm-baseline/verify_bridge_evidence.py llm-baseline/audit-output/bridge-trace
python3 -m unittest discover -s llm-baseline -p 'test_bridge_evidence.py'
```

수집(`collect_bridge_evidence.py`)과 검증(`verify_bridge_evidence.py`)을 분리했다. 수집기는 패키지의 `bridgeInitiations`에서 출발해 다음을 저장한다.

- 지갑의 Ethereum 거래·토큰 이동·내부 거래 이력(Blockscout, 첫 브리지 하루 전까지 페이지 수집). `ethereum_history.json`의 `reached_start`/`exhausted`로 수집 범위를 기록한다.
- Across: 출발 `FundsDeposited` 이벤트의 depositId로 Across 상태 API를 조회하고 fill 거래를 가져온다. Ethereum 도착은 탐색기 상세, Arbitrum 도착은 공개 RPC 영수증과 도착 블록 ±400,000 범위에서 지갑이 관련된 ERC20 Transfer 로그만 수집한다.
- POKT xPOKT(Wormhole): 출발 `LogMessagePublished`의 sender/sequence로 Wormholescan을 조회한다. 금액·72시간 이내·0 주소 발행 조건으로 도착 **후보**만 찾고, 확정은 검증기가 VAA 바이트로 한다.
- 모든 요청은 `responses/`에 원문 바이트, URL/요청 본문, HTTP 상태, 수집 시각, SHA-256과 함께 남고 `requests.json`에 목록화된다. RPC는 읽기 전용 메서드만 허용한다. 같은 명령을 재실행하면 저장된 200 응답을 재사용한다.

검증기는 `verified_bridges.json`에 브리지별 개별 체크와 `confirmed`(모든 체크 통과)를 기록한다.

- Across: 출발 거래 성공, 상태 API의 출발 해시·체인·depositId·filled 일치, 도착 거래 성공, 공식 SpokePool이 발생시킨 `FilledRelay`의 금액·토큰·depositor·recipient(갱신값 포함) 일치. Ethereum 도착은 SpokePool→수신자 내부 ETH 전송을 별도로 확인한다.
- Wormhole: 출발·도착 거래 성공, 도착 거래가 Relayer 대상이고 출발이 Adapter 대상인지, VAA 본문의 emitter chain/emitter/sequence/payload 일치, Relayer `Delivery`(status 0), xPOKT 발행 `Transfer`, Adapter `BridgedIn` 이벤트 일치. 후보 중 정확히 하나만 통과해야 확정한다.
- 32바이트 주소는 상위 12바이트가 0일 때만 EVM 주소로 줄인다. ABI 크기·이벤트 형식이 예상과 다르면 확정하지 않는다.
- 확정된 경우 도착 지연과 도착 ±24시간의 지갑 서명 거래(토큰 이동량 포함)를 `surrounding_actions`로 함께 적는다. 이는 관찰 사실이며, 자금은 대체 가능하므로 도착 자금이 그 거래에 쓰였다는 인과는 증명하지 않는다.

현재 결과(2026-10-17 수집): 4건 중 4건 확정. xPOKT→Ethereum 2건(지연 1,488초·1,240초), Across→Arbitrum 1건, Across→Ethereum 1건(내부 ETH 전송 확인). Arbitrum 도착은 프로토콜 표기 출력 자산(WETH)과 fill만 확인했고 수신자의 네이티브 수령은 독립 추적하지 않았다(`native_transfer_verified: null`). 이력 페이지는 시작 시점까지 도달했으나 전체 소진은 아니다.

한계와 해석:

- 확정은 수집한 공급자 응답(탐색기·브리지 API·공개 RPC) 범위의 사실이다. Wormhole 가디언 서명이나 합의 자체를 독립 재검증하지 않았다.
- 각 결과의 `arbitrage`는 `unverified`, `bridge_purpose`는 `unknown`, `net_profit`은 null로 고정한다. 브리지 도착 확인만으로 아비트라지·소유관계·수익 라벨을 자동 승격하지 않는다. 전략 판단에 필요한 대응 시장 거래, 거래 전 재고, 동시점 시장가격, 전체 비용은 `missing_for_strategy`에 남긴다.
- evidence gate v1의 역할 판정 제한은 그대로다. 이 결과를 판정 근거로 쓰려면 별도의 증거 규격과 승인 조건을 먼저 정의해야 한다.
