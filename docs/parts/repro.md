# 상세 명세 (갈래: 재현 검증 보완 · 자동화 점수 보정)

기준 커밋 `aa50291`. 통합할 때 `docs/SPEC.md` 2장(모듈), 3장(파라미터), 4장(데이터 형식)과 `docs/USER_MANUAL.md` 3.3절(오프라인 재현)에 나눠 넣는다.
주소는 `0x1234…abcd` 처럼 앞뒤만 적는다. 결과 보고서는 [`data-pipeline/reports/REPRO_CALIBRATION.md`](../../data-pipeline/reports/REPRO_CALIBRATION.md) 에 있다.

## 1. 흐름에서의 위치

```
주소 선별(review_report.json) ┐
직접 근거 검증기(results.json) ├─> repro_check.py ─> radius-data/repro/repro_check.json ┐
정답셋 키·라벨·예측            ┘   (validate_screen_review.validate 포함)                 ├─> export_calibration.py ─> mockup-data/calibration.json ─> #/calibration
known_arb5 원문·대조군·영수증 캐시 ─> calibration_labels.py ─> calibrate_screen.py ─> calibration_result.json ┘
```

| 단계 | 입력 | 처리 | 출력 | 파일 |
| --- | --- | --- | --- | --- |
| 보고서 검증 | `review_report.json`, 선정 10건 원문 폴더, (직접 근거를 쓴 보고서면) 검증기 `results.json` | 원문·코드 해시, 수치 재현에 7.6 허점 검사(빈 보고서, 필수 해시, manifest 범위, 시점 섞임, 빈 이력, 해시 형식)를 더함 | 검사 목록 JSON | `data-pipeline/validate_screen_review.py` |
| 재현 대조 | 위 + `review-v3`·`selected-v4` `results.json`, 검증기 v1·v2 결과, 정답셋 키·라벨·재판정·예측, 화면 JSON 3개 | 화면 숫자를 원본에서 독립 구현으로 다시 계산해 비교 | `radius-data/repro/repro_check.json` | `data-pipeline/repro_check.py` |
| 보정 라벨 | known_arb5 원문, 300개 보고서, 검증기 표본·영수증 캐시, 대조군 목록, `selected10.md` | 출처별 자동화 라벨과 운영자 묶음 분할. known_arb5 는 같은 코드로 선별 | `calibration_labels.json`, `calibration_population.json`, `calibration_sources.json`, `known_arb5_raw/`, `cache/` | `data-pipeline/calibration_labels.py` |
| 보정 평가 | 위 라벨·주소 결과, (선택) 단계 비교용 보고서·검증기 결과 | 108개 설정을 학습 분할에서 고르고 보류 분할에서 현재 값과 비교, 적용 여부 결정 | `calibration_result.json` | `data-pipeline/calibrate_screen.py` |
| 화면 | `radius-data/repro/*.json` | 주소를 가리고 화면 값만 옮김 | `mockup-data/calibration.json` | `mockup-data/export_calibration.py`, `mockup-data/app/js/75-calibration.js` |

## 2. 모듈별 명세

### 2.1 `data-pipeline/validate_screen_review.py` (고침)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `validate(report, raw_dir, direct=None)` | 보고서 dict, 선정 10건 원문 폴더, 검증기 결과 dict | `{passed, checks[{check, passed, address}], scope}` | 아래 검사를 모두 돌린다. 형식이 틀린 검토 입력은 멈추지 않고 `reproduce:scoring` 실패로 남긴다 |
| `direct_digest(direct)` | 검증기 결과 dict | SHA-256 | `screen_scoring.apply` 가 주소 행에 적는 해시와 같은 방식(`json.dumps(sort_keys=True)`) |
| `is_sha(v)`, `is_tx(v)` | 값 | bool | 16진수 64자 / `0x` + 16진수 64자 |

새 검사 (기존 검사 이름은 그대로):

| 이름 | 실패 조건 | 허점 |
| --- | --- | --- |
| `nonempty:population`, `nonempty:selected` | 300개 주소 또는 대표 사례가 비었음 | 빈 보고서 |
| `required_hash:code_sha256:<파일>` | `REQUIRED_CODE` 9개 파일 해시 중 빠진 것 | 필수 해시 누락 |
| `required_hash:reference_sha256`, `required_hash:population_source_sha256` | 기준 문서 해시 없음, 이력 있는 주소의 원문 해시 없음 | 필수 해시 누락 |
| `required_hash:source_sha256`, `required_hash:episode_review_sha256` | 대표 사례의 원문·검토 입력 해시 없음 | 필수 해시 누락 |
| `manifest:present`, `manifest:matches_report` | `raw_dir/../collection_manifest.json` 이 없거나 보고서 `collection` 과 다름 | 범위 불일치 |
| `cache_range:to_block_matches_manifest` | 원문 파일의 `to_block` 이 manifest 와 다름 | 범위 불일치 |
| `cache_range:blocks_within_manifest` | 원문 전송·잔고 근거 블록이 manifest 종료 블록보다 뒤 | 범위 불일치 |
| `snapshot:population_to_block`, `snapshot:population_to_block_recorded`, `snapshot:selected_to_block` | 주소 행의 종료 블록이 manifest 와 다르거나 이력 있는 행에 없음 | 시점 섞임 |
| `snapshot:one_direct_document` | 주소 행이 서로 다른 검증기 문서를 가리키거나 일부 행만 가리킴 | 시점 섞임 |
| `direct:document_supplied`, `direct:digest_matches` | 보고서가 직접 근거를 썼는데 `direct` 가 없음, 해시가 다름 | 시점 섞임 |
| `snapshot:direct_within_to_block` | 검증기 거래 블록이 검증기 `to_block` 보다 뒤 | 시점 섞임 |
| `snapshot:direct_not_after_manifest` | 검증기 `to_block` 이나 그 거래 블록이 manifest 종료 블록보다 뒤 (수집 뒤 정보가 판정에 들어감). 앞선 경우만 허용한다. 실제: 직접 근거 v2 53,182,362 ≤ 300개 수집 53,200,187 | 시점 섞임 |
| `population:unique_addresses` | 주소 행에 같은 주소가 둘 이상 | 최종 표시 판정 |
| `selected:matches_population` | 대표 사례 `current` 가 같은 주소의 주소 행과 다름 (PDF·CSV 쪽 단계·문구 변조) | 최종 표시 판정 |
| `scoring:display_fields` | 주소 행의 `group`·`assessment`·`automation_score` 가 `scoring` 의 `level`·`label`·`score` 와 다름 | 최종 표시 판정 |
| `empty_history_pending` | `records=0` 인 주소가 `pending_data` 가 아님 | 빈 이력 양성 |
| `hash_format`, `hash_format:population_validated` | 검토 입력·검증 거래·순증가 감사·잔고 근거 해시가 `0x`+64 hex 가 아님 | 해시 형식 |

CLI: `validate_screen_review.py --report PATH --raw-dir DIR [--direct-evidence PATH] --output PATH`. 실패하면 종료 코드 1.
보고서의 순증가 감사 원문(`gain_audit[].source_file`)은 현재 폴더 또는 원문 폴더의 상위 폴더 기준 상대 경로로 찾는다.

### 2.2 `data-pipeline/repro_check.py` (새 파일)

`screen_scoring`·`evaluate_answer_set`·`export_*` 를 가져오지 않고 같은 규칙을 따로 구현한다. EntryPoint 주소와 7개 근거 이름도 이 파일에 따로 적는다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `validated_txs(direct)` | 검증기 결과 | `{eoa: {거래 해시}}` | `arbitrage_validated` 이고 7개 근거가 모두 `met`·근거 있음인 거래 |
| `stage(row, n_validated)` | 주소 결과 1개, 독립 검증 거래 수 | `(단계, 점수, 항목별 점수)` | 이력이 비면 `('pending_data', None, None)`. 그 밖은 SPEC 5.1 표와 같은 규칙 (가중치 1, 기준점 2) |
| `check_screen(screen, report_bytes, base_results, selected_results, direct, direct_bytes=None)` | `screen_review.json`, 보고서 바이트, `review-v3`·`selected-v4` 결과 행, 검증기 결과 | (검사 목록, 요약) | 주소별 단계·점수·검증기 링크, 단계별 개수, 아비트라지 단계 합, 보고서 `group`, 빈 이력 보류, 화면 가중치 |
| `check_direct(shown, docs, docs_bytes, v1_docs, v6_report, screen)` | `direct_evidence.json`, 검증기 v2 결과 3개(+바이트), v1 결과, v6 보고서, `screen_review.json` | (검사 목록, 요약) | 원본 해시, 상태별 개수(전체·주소별·대상별), 상세 거래 목록, 근거 상태, 가린 주소, v1 개수, v6→v8 단계 변화 |
| `label_rows(key, labels, adjudicated, predictions, random300)` | 블라인드 키, 라벨 CSV 행, 재판정 행, 예측, 300개 결과 | 행 목록 | 재판정 `true_label` 이 라벨러 라벨보다 우선, 정답셋 예측이 300개 결과보다 우선 |
| `counts(rows, drop_unclear)` | 행, `unclear` 제외 여부 | `precision`·`recall`·`hold` 의 (k, n), 거짓 검증, 확정 놓침 | 보류는 재현율에서 놓친 것으로 센다 |
| `wilson95(k, n)` | 정수 | `[하한, 상한]` (소수 4자리) 또는 None | Wilson 95% 구간 |
| `check_answer_set(shown, inputs, file_hashes)` | `answer_set_eval.json`, 입력 dict, 입력 파일 해시 | (검사 목록, 요약) | v1·v2 의 (a) 전체·(b) 재판정 밖 정밀도·재현율·구간·보류율·오류 수, 최상위 값, 2차 블라인드 정밀도, 라벨 출처 문구 |
| `run(data, mockup)` | radius-data 경로, mockup-data 경로 | 결과 dict | 위 넷과 `validate_screen_review.validate` 를 모두 돌림. `summary.time_points{direct_to_block, manifest_to_block}` 에 두 자료의 종료 블록을 적는다. 보고서 검증은 radius-data 의 상위 폴더에서 상대 경로로 돌린다(자금 흐름 원문 경로가 그 기준이라서) |

CLI: `repro_check.py [--data DIR] [--mockup DIR] [--out PATH]`. 기본 출력 `<data>/repro/repro_check.json`. 하나라도 실패하면 종료 코드 1.

### 2.3 `data-pipeline/calibration_labels.py` (새 파일)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `bundler_evidence(address, receipts)` | 주소, 표본 거래 영수증 | `{is_bundler, sampled, bundle_txs, share, distinct_userop_senders, evidence_tx_hashes}` | 묶음 거래 = 이 주소가 보냈고 받는 쪽이 공식 EntryPoint 이며 그 EntryPoint 가 `UserOperationEvent` 를 낸 거래. 표본 10건 이상, 비중 80% 이상, UserOperation 보낸 계정(자기 제외) 2곳 이상이면 번들러 |
| `manager_judgments(md_text)` | `selected10.md` 본문 | `[(주소, 판정)]` | 표의 `담당자 판정` 칸 중 `검토 대기`·빈칸이 아닌 값 |
| `manager_label(value)` | 판정 문구 | True / False / None | 사람·일반 사용자 → False, 봇·자동화 → True |
| `split_groups(rows)` | 라벨 행 | 같은 목록 (`split` 추가) | 같은 `group` 은 같은 쪽. 계급마다 묶음을 크기 내림차순·이름 SHA-256 순으로 놓고 주소가 적은 쪽에 넣음 |
| `Cached(old, new).call(method, params)` | RPC 메서드·인자 | 결과 | 기존 캐시(읽기 전용)에 없을 때만 새 캐시를 씀. `retrieved_at` 은 캐시의 수신 시각 |
| `transport(url)` | 엔드포인트 | 요청 함수 | 요청 간격 0.25초(초당 4건 이하), 429·5xx 는 1·2·4·8·16초 지수 백오프. 오류 메시지에 URL(키)을 넣지 않음 |
| `screen_known(raw_dir, source, save_dir)` | known_arb5 원문 폴더, 캐시, 저장 폴더 | `[(주소 결과, 원문)]` | 원문을 복사해 매도 후보 잔고 근거만 채우고 `screen_addresses.screen` 을 돌림. 원래 원문 파일은 고치지 않음 |
| `build(data, out, offline=True, key=None)` | 경로, 오프라인 여부, 키 | (라벨, 제외 목록, 주소 결과, 요약) | 아래 라벨 출처 표 |

라벨 출처:

| `label_source` | 라벨 | 근거 | `group` (분할 묶음) |
| --- | --- | --- | --- |
| `known_arb5` | 자동화 | 기업 담당자가 주소 단위로 알려 줌 | `contract:<최다 상대>` (같은 컨트랙트를 주로 부르면 한 묶음) |
| `erc4337_bundler` | 자동화 | 300개 표본 영수증으로 `bundler_evidence` 충족 | 같은 앞 6자를 쓰는 번들러가 2개 이상이면 `bundler-prefix:<앞 6자>`, 아니면 주소 |
| `controls_human` | 자동화 아님 | v2 규칙이 고른 대조군 (사람 확인 아님). 검증기 v2 가 아비트라지 거래를 확인했거나 번들러면 제외 | 주소 |
| `manager_selected10` | 판정 문구대로 | `selected10.md` 담당자 판정 | 주소 |
| `controls_automation` | 없음 | 번들러 여부만 확인. 번들러가 아닌 주소는 제외(우리 규칙이 고른 주소) | - |

CLI: `calibration_labels.py [--data DIR] [--out DIR] [--offline]`. 기본 출력 `<data>/repro`. 온라인이면 `RADIUS_ENV_FILE` 또는 저장소 루트 `.env` 의 `ALCHEMY_API_KEY` 를 쓴다.

### 2.4 `data-pipeline/calibrate_screen.py` (고침)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `metrics(rows, config)` | (주소 결과, 라벨) 목록, 설정 | 지표 dict | `records=0` 인 주소는 점수 없이 보류로 셈. `abstain_rate`, `precision_ci`, `recall_ci`(Wilson 95%) 추가 |
| `evaluate(population, labels)` | 주소 결과, 라벨 행 | 결과 dict | 근거 해시가 `0x`+64 hex 가 아니면, 같은 `group` 이 두 분할에 있으면 `ValueError`. `current`(현재 값의 학습·보류 지표), `label_counts`, `ties`, `decision` 추가 |
| `decide(validation_current, validation_proposal, counts, proposal_config)` | 보류 분할 지표 둘, 보류 분할 양성·음성 수, 학습 최고 설정 | `{apply, config, reason}` | 보류 분할에 양성·음성이 각각 `MIN_PER_CLASS`(5) 이상이고, 학습 최고 설정이 F1 이 더 높고 오탐이 늘지 않을 때만 적용. 아니면 `DEFAULT` |
| `stage_counts(population, config, direct=None)` | 주소 결과, 설정, 검증기 결과 | `{주소: 단계}` | 이력이 빈 행은 그대로 `pending_data`, `group='error'` 행은 뺀다 |

`decide` 의 `reason` 에는 실제로 모자란 계급만 적는다(예: "보류 분할의 음성 1개가 5개 미만이라 …").

CLI: `calibrate_screen.py --report PATH --labels PATH --output PATH [--stage-report PATH --direct-evidence PATH]`. `--stage-report` 와 `--direct-evidence` 는 함께 줘야 한다(하나만 주면 인자 오류). 주면 `stages{report_counts, current, proposal, applied, transitions}` 를 더하고, 현재 값으로 다시 센 단계가 보고서 단계와 다르면 종료한다(잘못된 직접 근거 문서를 주면 아비트라지 단계가 사라지기 때문).
설정을 자동으로 바꾸지 않는다(`auto_applied=False`, `calibrated=False`). 적용하려면 `screen_scoring.DEFAULT` 를 사람이 고쳐야 한다.

### 2.5 `mockup-data/export_calibration.py` (새 파일)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `export(root, exported_at=None)` | radius-data 경로 | `calibration.json` dict | 주소는 모두 가리고 거래 해시는 싣지 않는다 |
| `hole_rows(checks)` | 재현 검사 목록 | 허점별 `{id, title, how, checks, passed, negative_tests}` | 검사 이름 앞부분(`HOLES.prefixes`) 또는 묶음(`HOLES.categories`)으로 셈. 한 검사가 두 허점에 셀 수 있다 |

CLI: `export_calibration.py [--root DIR] [출력]`.

### 2.6 화면 `#/calibration` (`mockup-data/app/js/75-calibration.js`)

`D.calib`(= `calibration.json`)을 그대로 보여 준다. 다시 계산하지 않는다. 구역: 요약 숫자 4개, 재현 검증(묶음별·허점별 통과 수, 음성 테스트 이름), 자동화 점수 보정(라벨 출처, 제외 이유, 설정별 지표, 결론, 적용했다면의 단계 수, 라벨 목록), 한계.
공유 파일에는 사이드바 링크 1줄(`00-core.js`), 경로 1줄(`10-router.js`), 데이터 2줄+키 1개(`build_mockup.py`)만 더했다.

## 3. 파라미터

| 이름 | 값 | 위치 | 뜻 |
| --- | --- | --- | --- |
| `REQUIRED_CODE` | 9개 파일 | `validate_screen_review.py` | 보고서 `code_sha256` 에 꼭 있어야 하는 파일 |
| `BUNDLER_MIN_TXS` | 10 | `calibration_labels.py` | 번들러 판정에 필요한 표본 거래 수 |
| `BUNDLER_MIN_SHARE` | 0.8 | 같음 | 묶음 거래 비중 |
| `BUNDLER_MIN_SENDERS` | 2 | 같음 | UserOperation 보낸 계정 수 (자기 제외) |
| `MIN_INTERVAL` | 0.25초 | 같음 | 새 RPC 요청 간격 |
| `MIN_PER_CLASS` | 5 | `calibrate_screen.py` | 새 설정 적용을 판단하는 데 필요한 보류 분할의 양성·음성 수 |
| 후보 설정 | 가중치 0.5/1/1.5 (3개 항목) × 기준점 1.5/2/2.5/3 = 108개 | `calibrate_screen.py` (기존) | |
| 선택 기준 | 학습 F1 → 오탐 적음 → 판정 비율 높음 | 같음 (기존) | 동률이면 먼저 나온 후보 |

## 4. 데이터 형식

### 4.1 `radius-data/repro/repro_check.json`

| 키 | 담은 내용 |
| --- | --- |
| `generated_at`, `code_sha256` | 생성 시각, `repro_check.py`·`validate_screen_review.py` 해시 |
| `sources` | 입력 파일별 SHA-256 (보고서, 검증기 v1·v2 결과, 주소 선별 결과, 화면 JSON 3개) |
| `passed`, `total`, `total_passed` | 전체 통과 여부와 수 |
| `by_category` | `report`·`screen`·`direct`·`answer_set` 별 `{name, checks, passed}` |
| `summary` | 다시 계산한 주요 값: `screen{counts, arbitrage}`, `direct{transactions, validated}`, `answer_set{v1, v2: {precision, recall}}` |
| `checks[]` | `{category, check, passed, detail}`. 주소는 가린 값 |

### 4.2 `radius-data/repro/calibration_*.json`

| 파일 | 담은 내용 |
| --- | --- |
| `calibration_labels.json` | 라벨 행: `address`, `automation_label`, `label_source`, `reviewer`(출처 설명. 사람 확인이 아니면 그렇게 적음), `rationale`, `group`, `split`, `evidence_tx_hashes`, `to_block`/`fetched_at` |
| `calibration_population.json` | `population[]`: 300개 보고서 행 + known_arb5 5개 선별 결과(`source_sha256` 은 근거를 채운 복사본, `original_source_sha256` 은 원래 원문) |
| `calibration_sources.json` | `counts`, `splits`, `excluded[]`, `controls_automation`, `manager_selected10{judgments_found}`, `bundler_rule{checked: 주소별 bundler_evidence}`, `known_screen`, `time_points`, `new_requests`(이번 실행), `cache_responses`(캐시에 쌓인 네트워크 응답 수), `inputs`·`code_sha256` |
| `calibration_result.json` | `calibrate_screen.evaluate` 결과 + `stages` |

### 4.3 `mockup-data/calibration.json` (화면 `#/calibration` 입력)

| 키 | 담은 내용 |
| --- | --- |
| `meta` | `exported_at`, `generator`, `sources`(위 5개 파일 SHA-256), `repro_generated_at`, `labels_generated_at`, `network_requests` |
| `repro` | `total`, `passed`, `all_passed`, `by_category`, `holes[]{id, title, how, checks, passed, negative_tests, note?}`(시점 허점의 `note` 에 실제 두 종료 블록), `summary`, `reused{categories, checks, passed}`(원래 계산 함수를 다시 부른 묶음 = `report`), `independent{…}`(따로 짠 계산 = `screen`·`direct`·`answer_set`), `failures[]`, `scope` |
| `calibration` | `sources[]{source, name, basis, positive, negative, excluded, found?}`, `splits`, `ties`, `excluded[]{address(가림), source, reason}`, `current`·`proposal`{`config`, `train`, `validation`: TP·FP·TN·FN·보류·정밀도·재현율·F1·보류율·구간}, `candidates`, `decision`, `stages`, `labels[]{address(가림), source, label, split, stage, score, components, proposal_score, proposal_positive}`, `bundler_rule`, `known_time_point`, `human_labels` |

## 5. 사용법 (오프라인 재현)

저장소 루트에서, `R=<radius-data 경로>`:

| 순서 | 명령 | 확인한 결과 |
| --- | --- | --- |
| 1 | `python3 data-pipeline/calibration_labels.py --data $R --offline` | 라벨 양성 20 · 음성 2, 학습 10+1 · 보류 10+1, 제외 4, 새 요청 0 |
| 2 | `python3 data-pipeline/calibrate_screen.py --report $R/repro/calibration_population.json --labels $R/repro/calibration_labels.json --output $R/repro/calibration_result.json --stage-report $R/random300/deliverables-v8-direct/review_report.json --direct-evidence $R/direct_evidence/random300_v2/results.json` | `evaluated_proposal`, 결론 현재 값 유지 |
| 3 | `python3 data-pipeline/repro_check.py --data $R` | 검사 1,500개 통과 (독립 재계산 72 + 원래 함수 재실행 1,428) |
| 4 | `python3 mockup-data/export_calibration.py` | `mockup-data/calibration.json` |
| 5 | `python3 data-pipeline/validate_screen_review.py --report $R/random300/deliverables-v8-direct/review_report.json --raw-dir $R/random300/selected-v4/raw --direct-evidence $R/direct_evidence/random300_v2/results.json --output <출력>` | 검사 1,428개 통과 (radius-data 의 상위 폴더에서 실행) |

1번에서 `--offline` 을 빼면 캐시에 없는 요청만 Alchemy 로 보낸다. 지금 캐시로는 새 요청이 없다.

통합 뒤 다른 갈래가 `REQUIRED_CODE` 9개 파일(`screen_scoring.py`, `mockup-data/rules.js` 등)을 고치면 v8 보고서의 `code_sha256:*` 검사가 실패한다(의도한 동작). 그때는 300개 보고서를 새 코드로 다시 만든 뒤 3 → 4 순서로 다시 돌린다. `USER_MANUAL.md` 3.3절과 `mockup-data/VERIFY.md` 의 `validate_screen_review.py` 명령(v6 보고서, `--direct-evidence` 없음)은 지금 코드와 맞지 않으므로 위 5번 명령으로 바꿔야 한다.
