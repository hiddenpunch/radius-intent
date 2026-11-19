# 재현 검증 보완과 자동화 점수 보정

2026-11-14. 기준 커밋 `aa50291`. 함수·입력·출력 명세는 [`docs/SPEC.md`](../../docs/SPEC.md) 2.20절.

**통합 뒤 (feat/final-web, 2026-11-14)**: 청산 판정 갈래가 `screen_scoring.py`·`build_screen_report.py` 를 고쳐 화면 원본이 v9 보고서(`radius-data/liquidation/deliverables-v9-liquidation`, 검증기 v2 + 청산 판정)로 바뀌었다. 그래서 `repro_check.py` 가 v9 보고서와 청산 판정 결과(`liquidation/random300/results.json`)를 읽게 하고, 독립 재계산 `stage()` 에 청산 단계를, 보고서 검증기에 청산 문서 검사(`liquidation:document_supplied`, `liquidation:digest_matches`)와 청산 문서를 넣은 점수 재현을, 화면 대조에 `liquidation_link_per_address` 를 더했다. 다시 돌린 결과는 **검사 1,503개 모두 통과**(보고서 검증기 1,430 + 독립 재계산 73: 화면 12 · 직접 근거 18 · 정답셋 43)다. 아래 본문의 1,500/1,428/72 는 통합 전(v8 보고서) 값이다. 다시 계산한 단계·검증 거래·정답셋 숫자는 같다(123/91/61/16/9, 521건, 46/46 · 46/71). 보정 결과(`calibration_result.json`)는 v8 보고서로 만든 그대로다(v8 과 v9 의 단계가 같음).

요약:

- 중간보고서 7.6 이 남긴 검증기 허점 6개를 막고, 각 허점마다 "변조한 입력이면 실패" 하는 음성 테스트를 넣었다. 원래 검증기는 빈 보고서를 검사 0개·통과로 냈다.
- 지금 화면 데이터(300개 주소 `deliverables-v8-direct`, 직접 근거 v2, 정답셋 평가)에 돌려 **검사 1,500개가 모두 통과**했다. 이 중 **독립 재계산은 72개**(화면 단계 11 · 직접 근거 18 · 정답셋 43)로, 원래 계산 함수를 쓰지 않고 따로 짠 계산이다. 나머지 **1,428개는 보고서 검증기**로, 원래 계산 함수(`screen_addresses.screen`, `screen_flows.investigate`, `screen_scoring.score`, `audit_screen_gains.assess`)를 다시 돌려 원문·코드 해시·수치를 맞춰 본 것이라 공통 구현 오류는 잡지 못한다.
- 직접 근거 v2(블록 53,182,362)와 300개 주소 수집(블록 53,200,187)은 **시점이 다르다**(17,825블록, 약 10시간). 직접 근거가 앞선 경우만 허용하고, 뒤면 실패하도록 검사를 더했다.
- 자동화 점수 보정은 라벨이 양성 20 · 음성 2 뿐이고 음성도 사람 확인 라벨이 아니어서, **현재 값(가중치 1·1·1, 기준점 2)을 유지**했다.
- 기존 결과(정답셋 예비 라벨 일치(통과 중) 46/46, 예비 라벨 아비트라지 중 찾은 비율 46/71(예비 라벨 기준, 성능이 아니라 AI 라벨과의 일치), 300개 중 아비트라지 단계 25개, 검증된 거래 521건)는 바뀌지 않았다. 이번 작업은 판정 코드를 고치지 않았고, 이 숫자들을 원본에서 다시 계산해 같음을 확인했다.

## 1. 재현 검증 보완 (C)

### 1.1 허점과 막은 방법

| # | 허점 (중간보고서 7.6) | 막은 방법 | 실제 데이터 검사 | 음성 테스트 (`test_repro_check.py`) |
| --- | --- | --- | --- | --- |
| 1 | 빈 보고서·필수 해시 누락이어도 통과 | 주소·대표 사례가 비면 실패. 코드 9개 파일·기준 문서·원문·검토 입력 해시가 없으면 실패 (예전에는 해시가 없으면 멈췄다) | 33/33 | `test_empty_report_fails`, `test_missing_required_hash_fails`, `test_missing_review_and_population_hash_fails` |
| 2 | 원문 캐시와 manifest 범위 불일치 | manifest 가 보고서 `collection` 과 같아야 하고, 원문의 `to_block` 이 같아야 하며, 원문 전송·잔고 근거 블록이 종료 블록을 넘으면 실패 | 22/22 | `test_manifest_mismatch_fails`, `test_cache_block_beyond_manifest_fails` |
| 3 | 서로 다른 시점 데이터가 섞여도 통과 | 300개 행과 대표 사례의 종료 블록이 manifest 와 같아야 함. 주소 행이 가리키는 직접 근거 문서가 하나여야 하고, 그 문서를 주지 않으면 실패(점수 재현에도 그 문서를 씀). 검증기 거래가 검증기 종료 블록을 넘으면 실패. **직접 근거 문서의 종료 블록이나 그 거래가 manifest 종료 블록보다 뒤면 실패**(`snapshot:direct_not_after_manifest`). 실제 자료는 직접 근거 v2 가 53,182,362, 주소 수집이 53,200,187 이라 시점이 다르며, 직접 근거가 앞선 이 경우만 허용한다 | 17/17 | `test_mixed_to_block_fails`, `test_population_to_block_missing_fails`, `test_two_direct_documents_fail`, `test_direct_document_required`, `test_direct_after_manifest_fails` |
| 4 | 최종 표시 판정을 대조하지 않음 | `screen_review.json` 의 300개 단계·점수·검증 거래 수를, 주소 선별 결과(`review-v3`, `selected-v4` `results.json`)와 직접 근거 v2 결과로 따로 다시 계산해 비교. 보고서 안에서도 대표 사례가 같은 주소 행과 다르거나(`selected:matches_population`), 표시 단계·문구·점수가 `scoring` 과 다르거나(`scoring:display_fields`), 주소 행이 겹치면(`population:unique_addresses`) 실패 | 14/14 | `test_screen_stage_tamper_fails`, `test_screen_count_tamper_fails`, `test_selected_display_tamper_fails`, `test_duplicate_population_row_fails` |
| 5 | 이력이 빈 양성의 보류 처리 | 이력이 빈 주소(`records=0`)가 판정 보류가 아니면 실패. 독립 재계산도 직접 근거가 있어도 보류로 둔다. 보정 평가에서도 빈 이력은 음성이 아니라 보류로 센다 | 2/2 | `test_empty_history_positive_fails`, `test_empty_history_stage_is_pending`, `test_empty_history_positive_is_abstain_not_negative` |
| 6 | 라벨 근거 해시 형식 미검사 | 검토 입력·검증 거래·순증가 감사·잔고 근거 해시가 `0x`+64 hex 가 아니면 실패. 보정 라벨(`calibrate_screen.evaluate`)도 같은 형식이 아니면 거부 | 11/11 | `test_bad_review_hash_fails`, `test_bad_label_hash_rejected` |
| + | 직접 근거 화면 숫자 | `direct_evidence.json` 의 상태별 개수(전체·주소별·대상별), 상세 거래, 근거 상태, 가린 주소, v1 개수, v6→v8 단계 변화를 검증기 결과에서 다시 셈. 원본에 없는 상세 거래는 멈추지 않고 실패로 남김 | 18/18 | `test_direct_count_tamper_fails`, `test_unknown_detail_tx_fails_not_crashes` |
| + | 정답셋 평가 숫자 | `answer_set_eval.json` 의 v1·v2 예비 라벨 일치(통과 중)·예비 라벨 아비트라지 중 찾은 비율·Wilson 구간·보류율·오류 수, 최상위 값, 2차 블라인드 예비 라벨 일치(통과 중)를 키·예비 라벨·재판정·예측에서 다시 계산 | 43/43 | `test_answer_set_precision_tamper_fails`, `test_answer_set_ci_tamper_fails` |

한 검사가 두 줄에 함께 셀 수 있다(5번의 화면 쪽 검사는 4번에도 셈).

### 1.2 실제 데이터 실행 결과

`python3 data-pipeline/repro_check.py --data <radius-data>` (네트워크 없음, 약 3초):

| 묶음 | 통과/검사 |
| --- | --- |
| 보고서 검증기 (`validate_screen_review.validate`, 원문·코드 해시·수치 재현·잔고 공식 + 위 허점 검사) · 원래 계산 함수로 다시 돌림 | 1,428/1,428 |
| 주소 검사 화면의 단계·점수 · 독립 재계산 | 11/11 |
| 직접 근거 화면의 개수 · 독립 재계산 | 18/18 |
| 정답셋 평가 숫자 · 독립 재계산 | 43/43 |
| 합계 (독립 재계산 72 + 원래 함수 재실행 1,428) | **1,500/1,500** |

다시 계산한 값: 300개 단계 = 자동화 의심 123 · 근거 부족 91 · 판정 보류 61 · 에피소드 근거 16 · 정황 강함 9 (아비트라지 단계 25), 검증기 v2 13,251건 중 검증 521건, 정답셋 v2 예비 라벨 일치(통과 중) 46/46 · 예비 라벨 아비트라지 중 찾은 비율 46/71 (재판정 58건 밖 35/35 · 35/56), v1 19/19 · 19/71, 판정 정확도 95/95, 2차 블라인드 146/150.

보고서 검증기만 보면, 같은 v8 보고서에 예전 검증기는 검사 1,341개를 냈고 고친 검증기는 1,428개(87개 추가)를 낸다. v8 보고서는 직접 근거를 썼으므로 이제 `--direct-evidence` 없이 돌리면 `direct:*` 2개가 실패한다(의도한 동작).

### 1.3 발견한 것

- **원래 검증기는 빈 보고서(`selected=[]`, `code_sha256={}`)를 검사 0개로 통과시켰다.** 고친 뒤에는 실패한다.
- **v6 보고서(`deliverables-v6`)는 지금 코드로 검증하면 `code_sha256:data-pipeline/screen_scoring.py` 1개가 실패한다.** 고치기 전 검증기로 돌려도 같다(1,341개 중 1개 실패). 직접 근거 v2 연결 때 `screen_scoring.py` 가 바뀌었기 때문이다. `USER_MANUAL.md` 3.3절 5번 "검사 1,341개 통과"는 지금 코드 기준으로는 맞지 않는다. 이번 갈래에서는 문서를 고치지 않았다(통합 때 반영할 것).
- **직접 근거 v2 와 300개 주소 수집은 시점이 다르다.** 직접 근거 v2 의 종료 블록은 53,182,362(`0x32b7f9a`), 300개 수집 manifest 는 53,200,187(`0x32bc53b`)로 17,825블록(약 10시간) 차이다. 고치기 전 검사(`snapshot:direct_within_to_block`)는 검증기 거래가 검증기 자신의 종료 블록 안에 있는지만 봐서, 직접 근거가 수집보다 뒤(미래 정보)여도 통과했다. 이제 `snapshot:direct_not_after_manifest` 가 이를 막는다. 지금 자료는 직접 근거가 앞서므로 통과한다. 다만 직접 근거가 보지 못한 마지막 17,825블록의 거래는 아비트라지 단계 판정에 들어가지 않는다.
- **5번(빈 이력) 검사는 지금 데이터에서는 빈 검사다.** 300개 중 이력이 빈 주소가 0개라 통과는 "어긴 행이 없음"일 뿐이다. 음성 테스트로만 동작을 확인했다.
- 원래 검증기의 `reproduce:scoring` 은 직접 근거 문서 없이 점수를 다시 계산했다. 대표 10건에 검증 거래가 없어서 우연히 맞았다. 이제 문서를 받아 같은 입력으로 다시 계산한다.

### 1.4 독립성의 한계

- 대조용 계산은 따로 짰지만, 규칙(점수 항목, 단계 조건, 라벨 우선순위)은 같은 명세(SPEC 5.1, `evaluate_answer_set.py` 머리말)를 보고 옮겼다. 명세 자체가 틀렸다면 둘 다 틀린다.
- 보고서 검증기 1,428개는 예전처럼 `screen_addresses.screen`, `screen_flows.investigate`, `screen_scoring.score`, `audit_screen_gains.assess` 등 원래 함수를 다시 부른다. 이 검사들은 원문·코드가 그대로인지와 계산이 다시 나오는지를 보지만, 그 함수 자체에 있는 오류(공통 구현 오류)는 잡지 못한다. 독립 재계산은 72개(화면 단계·점수, 직접 근거 개수, 정답셋 숫자)뿐이고, 규칙 엔진(`rules.js`) 출력은 다시 짜지 않았다.
- 재현 검증은 "화면 숫자가 원본에서 다시 나오는가"만 본다. 라벨이 맞는지, 체인 위 사실이 맞는지는 보지 않는다.

## 2. 자동화 점수 보정 (B)

### 2.1 라벨 출처

| 출처 | 양성 | 음성 | 제외 | 근거와 한계 |
| --- | --- | --- | --- | --- |
| 기업 담당자가 알려 준 EOA (`known_arb5`) | 5 | 0 | 0 | 주소 단위로 알려 줌. 거래별 확인 아님. 300개보다 먼저(2026-10-28 02:21 UTC 무렵, 종료 블록 기록 없이) 받은 원문이라 같은 시점이 아님 |
| ERC-4337 번들러 (영수증 확인) | 15 | 0 | 1 | 300개 중 표본 50건 영수증에서 공식 EntryPoint 묶음 실행 비중 80% 이상, UserOperation 계정 2곳 이상. 최다 상대가 EntryPoint 인 16개 중 1개는 50건 모두 묶음 실행이지만 UserOperation 을 보낸 계정이 1곳뿐이라 제외. 규칙 판정, 사람 확인 아님 |
| 대조군 '자동화' (`controls_automation.txt`) | (위에 포함) | - | 2 | 5개 중 3개가 번들러(위 15개에 포함). 나머지 2개는 거래소 중계형으로 우리 규칙이 고른 주소라 라벨로 쓰지 않음 |
| 대조군 '사람에 가까움' (`controls_human.txt`) | 0 | 2 | 1 | 우리 v2 규칙이 고른 주소. 사람 확인 아님. 1개(`0x87d0…86ee`)는 직접 근거 검증기가 아비트라지 거래 13건을 확인해 라벨 충돌로 제외 |
| 대표 10건 담당자 판정 | 0 | 0 | 0 | **찾지 못함.** `radius-data/random300/selected10.md` 와 레포 `reports/random300_selected10.md` 의 '담당자 판정' 칸이 10건 모두 '검토 대기'다. `selected10_detail.md`, `radius-data/pkg`(기업 샘플 패키지), 레포 문서에서도 담당자의 사람/봇 판정을 찾지 못했다 |

라벨은 양성 20 · 음성 2 = 22개다. 음성 2개는 같은 규칙이 고른 주소라 점수와 순환 관계가 있고, 두 주소 모두 송신의 100% 를 한 컨트랙트로 보낸다(상대 집중 1점). 사람이라고 볼 독립 근거가 없다.

### 2.2 분할

같은 컨트랙트를 주로 부르는 주소(known_arb5 중 3개가 같은 컨트랙트)와 같은 앞자리(`0x4337…`)를 쓰는 번들러 8개는 같은 운영자일 수 있어 한 묶음으로 같은 쪽에 넣었다. 같은 운영자라는 주장은 아니고, 섞이지 않게 하려는 보수적 묶음이다. 그 밖의 운영 관계는 확인하지 않았다.

| 분할 | 양성 | 음성 |
| --- | --- | --- |
| 학습 | 10 | 1 |
| 보류(검증) | 10 | 1 |

### 2.3 설정별 결과

후보 108개(가중치 0.5/1/1.5 × 3항목, 기준점 1.5/2/2.5/3)를 학습 분할에서만 골랐다. 보류된 양성은 재현율에서 놓친 것으로 센다. 구간은 Wilson 95%.

| 설정 | 분할 | TP | FP | TN | FN | 보류 | 정밀도 | 재현율 | F1 | 보류율 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 현재 값 (1, 1, 1 / 2점) | 학습 | 1 | 0 | 1 | 9 | 0 | 1/1 (20.7%~100%) | 1/10 = 10% (1.8%~40.4%) | 0.18 | 0% |
| 현재 값 | 보류 | 2 | 0 | 1 | 8 | 0 | 2/2 (34.2%~100%) | 2/10 = 20% (5.7%~51.0%) | 0.33 | 0% |
| 학습 최고 (활동 1.5, 집중 0.5, 교대 0.5 / 1.5점) | 학습 | 10 | 0 | 1 | 0 | 0 | 10/10 (72.25%~100%) | 10/10 (72.25%~100%) | 1.00 | 0% |
| 학습 최고 | 보류 | 10 | 0 | 1 | 0 | 0 | 10/10 (72.25%~100%) | 10/10 (72.25%~100%) | 1.00 | 0% |

학습 F1·오탐이 같은 후보가 6개였고 그중 처음 것을 골랐다.

읽는 법:

- 현재 값이 양성을 많이 놓치는 이유는 대부분 번들러다. 번들러는 공식 EntryPoint 를 부르므로 상대 집중이 설계상 0점이고, 활동 1점만 받아 기준점 2점에 못 미친다. known_arb5 중 2개(`0xd863…0541`, `0xd9ff…76c3`)도 활동 1점뿐이다.
- 학습 최고 설정은 "활동 하나만 1점이면 자동화 의심"과 같다. 음성이 분할마다 1개라 이 설정이 일반 주소를 얼마나 잘못 잡는지(오탐)는 잴 수 없다.

### 2.4 결정: 현재 값 유지

보류 분할에 양성·음성이 각각 5개 이상 있고, 학습 최고 설정이 보류 분할에서 F1 이 더 높으면서 오탐이 늘지 않을 때만 새 설정을 적용하기로 정했다(`calibrate_screen.decide`). 보류 분할 음성이 1개라(양성 10개는 충분) 이 조건을 못 채워 **현재 값(가중치 1·1·1, 기준점 2)을 유지**한다. `screen_scoring.DEFAULT` 와 300개 결과는 바꾸지 않았다.

참고로, 학습 최고 설정을 300개에 적용했다면(적용하지 않음):

| 단계 | 지금 | 적용했다면 |
| --- | --- | --- |
| 아비트라지 봇 정황 강함 | 9 | 17 |
| 에피소드 근거 충족 | 16 | 8 |
| 자동화 의심 | 123 | 173 |
| 판정 보류 | 61 | 61 |
| 근거 부족 | 91 | 41 |

근거 부족 → 자동화 의심 50개, 에피소드 근거 → 정황 강함 8개. 기준점은 정황 강함 조건에도 쓰이므로 아비트라지 단계 안의 구성도 바뀐다(합 25 는 그대로). 근거 부족 91개 중 50개가 자동화 의심으로 오르는데, 이것이 맞는지 판단할 음성 라벨이 없다.

### 2.5 보정을 끝내려면

- 사람이 확인한 음성(일반 사용자) 라벨이 분할마다 5개 이상 필요하다. 대표 10건의 담당자 판정을 받으면 바로 `calibration_labels.py` 가 읽는다(표의 '담당자 판정' 칸).
- 번들러를 자동화 양성으로 볼지, 화면 목적(아비트라지 봇 후보 고르기)에 맞춰 "자동화이지만 우선순위 낮음"으로 둘지 먼저 정해야 한다. 지금 점수는 EntryPoint 집중을 일부러 0점으로 두어 번들러를 낮게 매긴다. 번들러를 양성으로 세면 이 설계와 부딪친다.

## 3. 네트워크 사용

- Alchemy 요청 **10건** (`eth_getBalance` 10건, Base 메인넷). known_arb5 중 1개 주소의 매도 후보 5건에 대해 블록 전후 잔고를 받았다. 같은 거래의 영수증 5건은 기존 캐시(`direct_evidence/cache`, 읽기 전용)에 있었다.
- 응답은 `radius-data/repro/cache/responses/` 에 `direct_evidence.Source` 형식(바이트 그대로 + SHA-256 + 요청)으로 저장했다. 요청 간격 0.25초, 429·5xx 는 지수 백오프.
- `--offline` 으로 다시 돌려 새 요청 0건, `calibration_labels.json`·`calibration_population.json` 이 바이트 단위로 같음을 확인했다.
- 그 밖의 단계(재현 대조, 보정 평가, 화면 내보내기)는 네트워크를 쓰지 않는다. `deploy/build.sh` 의 `build_mockup.py` 는 예전처럼 공개 RPC 로 예시 주소 nonce 를 조회한다(이 갈래에서 바꾸지 않음).

## 4. 재현

저장소 루트에서 `R=<radius-data 경로>`:

```bash
python3 data-pipeline/calibration_labels.py --data $R --offline
python3 data-pipeline/calibrate_screen.py --report $R/repro/calibration_population.json \
  --labels $R/repro/calibration_labels.json --output $R/repro/calibration_result.json \
  --stage-report $R/random300/deliverables-v8-direct/review_report.json \
  --direct-evidence $R/direct_evidence/random300_v2/results.json
python3 data-pipeline/repro_check.py --data $R
python3 mockup-data/export_calibration.py
```

`calibrate_screen.py` 는 `--stage-report` 와 `--direct-evidence` 를 함께 줘야 하고, 현재 값으로 다시 센 단계가 보고서와 다르면 멈춘다. 다른 갈래가 판정 코드(`REQUIRED_CODE` 9개 파일)를 고치면 v8 보고서의 코드 해시 검사가 실패하므로, 통합 뒤에는 보고서를 다시 만든 다음 `repro_check.py` → `export_calibration.py` 순서로 다시 돌린다.

결과 파일은 `radius-data/repro/`(레포 밖), 화면 데이터는 `mockup-data/calibration.json`(주소를 가림, 거래 해시 없음)이다.
