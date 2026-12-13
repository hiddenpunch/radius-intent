# 검증 화면(#/verify) 재생성과 출처 기록

`#/verify` 는 계산하지 않는다. **저장된 기대값**(`mockup-data/verify_expected.json`)과
**저장된 시스템 결과**(`data-pipeline/criteria_case_results.json`, `data-pipeline/criteria_case_inputs.json`,
`mockup-data/screen_review.json`)를 화면에서 나란히 비교할 뿐이다.
그래서 분석 코드를 고친 뒤 아래 순서로 결과 JSON 을 다시 만들지 않으면, 예전 코드 기준의 '일치'가 그대로 남는다.
이를 막으려고 각 JSON 에 만든 코드의 SHA-256 을 남기고, 테스트가 현재 코드와 다르면 실패한다(맨 아래).

## 분석 코드가 바뀌었을 때: 명령과 순서

경로는 레포 루트 기준이다. `radius-data/` 는 레포 밖(회사 데이터, gitignore)이며 워크트리에서는 원래 체크아웃의 것을 쓴다.

### 1. 주소 검사 시스템 결과 (300개 주소 · 레포 밖 산출물)

`screen_addresses.py`·`screen_checks.py`·`screen_scoring.py`·`screen_flows.py`·`audit_screen_gains.py`·
`build_screen_report.py`·`llm-baseline/build_packs.py`·`llm-baseline/run_rules.js`·`mockup-data/rules.js` 중 하나라도 바꿨다면 여기서부터.
저장된 전송 원문(raw)만으로 다시 계산한다 (네트워크·API 키 불필요).

```bash
python3 data-pipeline/screen_addresses.py radius-data/random300/addresses.txt \
  --out radius-data/random300/review-v3 --offline --workers 4 \
  --public-summary radius-data/random300/review-v3/masked-summary.md
python3 data-pipeline/screen_addresses.py radius-data/random300/selected10.txt \
  --out radius-data/random300/selected-v4 --offline --workers 4 --eth-back-limit 10000 \
  --public-summary radius-data/random300/selected-v4/masked-summary.md
python3 data-pipeline/audit_screen_gains.py --selected-dir radius-data/random300/selected-v4 \
  --addresses radius-data/random300/selected10.txt --offline
# PDF 까지 만든다: reportlab>=4.2,<5 필요
python3 data-pipeline/build_screen_report.py \
  --all-results radius-data/random300/review-v3/results.json \
  --selected-dir radius-data/random300/selected-v4 \
  --reference radius-data/random300/source_detail.txt \
  --out radius-data/random300/deliverables-v6
# 화면이 쓰는 v10 보고서 검증 (아래 '화면이 쓰는 보고서' 참고). v6 은 지금 코드로 검증하면 code_sha256 이 실패한다(의도한 동작)
python3 data-pipeline/validate_screen_review.py \
  --report radius-data/liquidation/deliverables-v10-direct-v3/review_report.json \
  --raw-dir radius-data/random300/selected-v4/raw \
  --direct-evidence radius-data/direct_evidence/random300_v3/results.json \
  --liquidation radius-data/liquidation/random300/results.json \
  --output <출력 경로>
```

원문을 새로 수집하려면 `--offline` 을 빼고 `.env` 의 `ALCHEMY_API_KEY` 로 돌린다
(자세한 옵션은 `data-pipeline/reports/SCREEN_REVIEW_v3.md`·`SCREEN_REVIEW_v4.md`).
새로 수집하면 관측 구간이 달라지므로 코드 수정 효과만으로 차이를 설명하지 않는다.

### 1-1. 직접 근거 검증기 (거래 단위 Atomic 에피소드 · 레포 밖 산출물)

`direct_evidence.py` 를 바꿨다면 저장된 RPC 원문(`radius-data/direct_evidence/cache/`)만으로 다시 판정한다 (네트워크·API 키 불필요).
방법·결과·한계는 `data-pipeline/reports/DIRECT_EVIDENCE.md`.

```bash
python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_known_arb5.json \
  --out radius-data/direct_evidence/known_arb5 --n 200 --offline
python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_controls.json \
  --out radius-data/direct_evidence/controls --n 50 --offline
python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_random300.json \
  --out radius-data/direct_evidence/random300 --n 50 --offline
# 공개 블록 정답셋 후보(선정은 검증기와 무관)와 그 예측: data-pipeline/reports/ANSWER_SET.md
python3 data-pipeline/collect_answer_set.py --out radius-data/answer_set --offline
python3 data-pipeline/direct_evidence.py --tx-list radius-data/answer_set/tx_hashes.txt \
  --out radius-data/answer_set --cache radius-data/answer_set/raw --offline
# 검증기 v2. v1 결과(위)는 비교용으로 그대로 둔다
D=radius-data/direct_evidence
python3 data-pipeline/direct_evidence.py --targets $D/targets_known_arb5.json --out $D/known_arb5_v2 --cache $D/cache --n 200 --offline
python3 data-pipeline/direct_evidence.py --targets $D/targets_controls.json --out $D/controls_v2 --cache $D/cache --n 50 --offline
python3 data-pipeline/direct_evidence.py --targets $D/targets_random300.json --out $D/random300_v2 --cache $D/cache --n 50 --offline
python3 data-pipeline/direct_evidence.py --tx-list radius-data/answer_set/tx_hashes.txt --out radius-data/answer_set \
  --cache radius-data/answer_set/raw --predictions-name predictions_v2.json --offline
# 검증기 v3 (화면이 쓰는 결과, 2026-12-04). v2 결과는 이전 검증기 비교(direct_evidence.json previous)와 정답셋 평가에 쓴다
python3 data-pipeline/direct_evidence.py --targets $D/targets_known_arb5.json --out $D/known_arb5_v3 --cache $D/cache --n 200 --offline
python3 data-pipeline/direct_evidence.py --targets $D/targets_controls.json --out $D/controls_v3 --cache $D/cache --n 50 --offline
python3 data-pipeline/direct_evidence.py --targets $D/targets_random300.json --out $D/random300_v3 --cache $D/cache --n 50 --offline
```

원문을 새로 받으려면 `--offline` 을 빼고 키를 준다 (워크트리에서는 `RADIUS_ENV_FILE=<원래 체크아웃>/.env`).
종료 블록은 `--to-block` 으로 고정되어 있어(기본 53,182,362) 같은 요청은 캐시를 다시 쓴다.

1단계 보고서에 검증 결과를 반영할 때만 `build_screen_report.py ... --direct-evidence radius-data/direct_evidence/<run>/results.json` 을 붙인다.
이 입력이 있어야 `arbitrage_episode`·`arbitrage_strong` 단계가 열린다. 위 1단계 기본 명령은 이 입력 없이 돌리며, 결과는 검증기 도입 전과 같다
(2026-11-09 재생성 비교: `review_report.json` 은 생성 시각과 코드 해시만 다름). 이 결과가 `deliverables-v6` 이다.

화면이 쓰는 보고서는 검증기 v3 와 청산 판정을 함께 켠 `radius-data/liquidation/deliverables-v10-direct-v3/` 이다 (아비트라지 정황 강함 9 · 에피소드 근거 24 ·
자동화 의심 121 · 판정 보류 61 · 근거 부족 85, 청산 단계 0). 만드는 명령은 연구 폴더 루트에서 1단계 `build_screen_report.py` 에
`--out radius-data/liquidation/deliverables-v10-direct-v3 --direct-evidence radius-data/direct_evidence/random300_v3/results.json --liquidation radius-data/liquidation/random300/results.json` (약 95초).
검증기 v2 와 청산 판정을 켠 이전 보고서 `radius-data/liquidation/deliverables-v9-liquidation/`(정황 강함 9 · 에피소드 근거 16 · 자동화 의심 123 · 판정 보류 61 · 근거 부족 91)는
`#/evidence` 의 이전 검증기 비교(`version_changes`)에 쓰고, 청산 판정 없이 검증기 v2 만 켠 `radius-data/random300/deliverables-v8-direct/` 는 v9 와 단계가 같아 비교용으로 남긴다.
검증기 v1 로 만든 `deliverables-v7-direct/`(정황 강함 4 · 에피소드 근거 5 · 자동화 의심 127 · 판정 보류 61 · 근거 부족 103)와 v6 은 그대로 둔다.
화면을 되돌리려면 2단계 명령에 그 경로를 준다.

### 2. 화면용 주소 검사 결과 (`mockup-data/screen_review.json`)

```bash
python3 mockup-data/export_screen_review.py     # 기본: deliverables-v10-direct-v3 (검증기 v3 + 청산 판정)
# 검증기 도입 전(v6)으로 만들 때: python3 mockup-data/export_screen_review.py radius-data/random300/deliverables-v6/review_report.json
```

보고서 옆 `*/raw/<주소>.json` 중 보고서의 `source_sha256` 과 같은 원문에서 근거 거래의 블록·시각·토큰 수량·원문 위치를 읽는다.
원문이 없거나 해시가 다르면 멈춘다.

### 2-1. 화면용 직접 근거 검증 결과 (`mockup-data/direct_evidence.json`)

```bash
python3 mockup-data/export_direct_evidence.py   # 2단계 다음에 실행 (screen_review.json 과 v6·v9 보고서를 함께 읽는다)
python3 mockup-data/export_direct_flows.py      # 같은 random300_v3 결과의 거래별 흐름 그래프 (direct_flows.json). 원문 캐시만 읽는다
```

`radius-data/direct_evidence/{random300_v3,known_arb5_v3,controls_v3}/results.json` 에서 뽑고, 비교용으로 이전 검증기 v2 결과(`{random300,known_arb5,controls}_v2/`)의 상태 개수를 `previous` 에 싣는다. 무작위 300개 주소는 주소별 상태 개수와
아비트라지 검증·청산·LP 회수 거래의 상세(순환·순이익·7개 근거와 로그 번호)를, 보류는 개수와 사유 분포만, 비아비트라지는 개수만 싣는다.
알려진 5개·대조군은 대상별 상태 개수만 싣고 주소는 `0x1234…abcd` 로 가린다. `stage_changes` 는 v6 → 현재(v10) 단계가 달라진 주소(`v6_group`, `group`, `label`, `validated`), `version_changes` 는 v9(검증기 v2) → v10(검증기 v3) 단계가 달라진 주소(`previous_group`, `group`, `validated_previous`, `validated`)다.
`meta.rules` 에 검증기 v3 결과의 규칙 이름이 있다.
화면은 `#/evidence` 와 `#/screen/<주소>` 의 거래 근거 구역에 이 값을 그대로 쓴다.

### 2-2. 정답셋 평가 (`mockup-data/answer_set_eval.json`)

예비 라벨(독립 판정 에이전트 + 원문 재판정 58건, 사람 라벨 아님)과 검증기 예측을 대조한 결과다. 레포 밖 `radius-data/` 의 입력으로 만든다
(기본 경로 `../radius-data`, 다른 곳이면 `--data`). 네트워크·API 키는 쓰지 않는다. 입력이 바뀌면 다시 만들어 커밋한다.

```bash
python3 data-pipeline/evaluate_answer_set.py            # → mockup-data/answer_set_eval.json
python3 data-pipeline/evaluate_answer_set.py --data <radius-data 경로> --out <출력 경로>
# 다른 예측 파일로: --predictions <파일> --random300 <파일>, v1 비교·블라인드 생략: --no-baseline
```

필요한 입력: `answer_set/blind/_key_DO_NOT_GIVE_LABELER.json`, `answer_set/blind/labeler/labels.csv`,
`answer_set/adjudication/adjudicated.csv`, `answer_set/predictions_v2.json`, `answer_set/candidates.json`, `direct_evidence/random300_v2/results.json`,
v1 비교용 `answer_set/predictions.json`·`direct_evidence/random300/results.json`,
2차 블라인드(있으면) `answer_set/blind_v2/{_key_DO_NOT_GIVE_LABELER.json, labeler/labels.csv}` 와 그 1회차 `answer_set/blind_v2_run1/`.
2차 블라인드 입력은 `data-pipeline/build_blind_v2.py` 로 만들고 `cd radius-data/answer_set/blind_v2/labeler && python3 label.py` 로 라벨을 붙인다(키 필요, 라벨러 로직은 그대로).
각 입력의 SHA-256 은 `generated_from` 에 남는다. 전체 주소·해시는 싣지 않는다(해시는 앞 10자·끝 4자, 주소는 앞 6자·끝 4자).
`data-pipeline/test_evaluate_answer_set.py` 가 이 파일이 새로 계산한 값과 같은지(radius-data 가 있을 때), 전체 주소·해시가 없는지 확인한다.

모양(요약, 전체 키는 `docs/SPEC.md` 4.6):

```json
{
  "labels_source": "독립 판정 에이전트 라벨(328건) + 원문 재판정 58건. 사람 라벨 아님",
  "n": 184,
  "by_stratum": { "S1": {"n": 150, "pool": 293, "weight": 1.9533, "precision": {"k": 46, "n": 46, "value": 1.0, "ci": [0.92, 1.0]}} },
  "confusion": { "S1": { "<최종 라벨>": { "<검증기 상태>": 0 } }, "S2": {}, "r300_validated": {}, "r300_other": {} },
  "precision": 1.0, "recall": 0.6479, "hold_rate": 0.4837,
  "ci": { "precision": [0.975, 1.0], "recall": [0.53, 0.75], "decisive_accuracy": [0.96, 1.0] },
  "precision_detail": {}, "recall_detail": {}, "decisive_accuracy": {},
  "hard_errors": [], "hold_reasons": {}, "r300_implication": {}, "labeller_check": {},
  "versions": { "v1": {"all_labelled": {}, "not_adjudicated": {}}, "v2": {} },
  "blind_v2": { "precision_new_validated": {"k": 146, "n": 150}, "false_positives": [], "run1": {} },
  "generated_from": {}, "notes": "한계·주의 (한 줄)"
}
```

최상위는 현재 검증기(v2) 값이다. `precision` 은 정답셋과 무작위 300개 주소 거래를 합친 값(150/150), `recall`·`hold_rate`·`decisive_accuracy` 는 정답셋만 센다.
`versions` 는 v1·v2 를 (a) 라벨 있는 정답셋 전체, (b) 재판정 58건 밖으로 나란히 둔다. `blind_v2` 는 새로 검증한 300개 주소 거래의 라벨러 일치율(자동 라벨)이다.
`ci` 는 Wilson 95% 구간 [하한, 상한], `confusion` 은 집합별로 행이 최종 라벨, 열이 검증기 상태다.
파일이 없으면 `#/evidence` 의 '정답셋 평가' 카드는 '예비 라벨 작업 중' 으로 남는다. 층 정의는 `data-pipeline/reports/ANSWER_SET.md`, 해석은 `data-pipeline/reports/EVALUATION.md`.

### 3. 판정 사례 시스템 결과 (`data-pipeline/criteria_case_results.json`)

`criteria_v2.py`·`link_candidates.py`·`apply_criteria.py` 등을 바꿨다면:

```bash
python3 data-pipeline/verify_pokt_link.py          # POKT 동일 자산 근거 (공유 근거 오프라인 재검증)
python3 data-pipeline/replay_pokt_candidates.py   # POKT 복수 후보 재현
python3 data-pipeline/apply_criteria.py           # criteria_case_results.json · CRITERIA_CASE_RESULTS.md
# 증거 DB 캐시에서 입력(criteria_case_inputs.json)부터 다시 뽑을 때: --cache <캐시 디렉터리>
```

### 4. 기대값 (`mockup-data/verify_expected.json`)

```bash
python3 mockup-data/verify_expected.py
```

시스템 코드와 따로 원본에서 다시 계산한다. **radius-data 가 있는 PC에서 실행해 커밋한다.**
주소 단계의 기대값은 원문에서 센 점수 단계에, 검증기 결과(`radius-data/direct_evidence/random300_v3/results.json`)의
서로 다른 검증 거래 수를 따로 적용해 만든다 (1건 이상 → 아비트라지 에피소드, 2건 이상이고 점수 기준 이상이며 매도 관측이 충분하면 정황 강함).
v7 전환으로 이 규칙을 추가했다. 추가 전에는 아비트라지로 올라간 9개 주소가 '단계' 항목에서 불일치로 나왔다.
radius-data 가 없으면 주소 검사 12개(대표 10 · 나머지 290 묶음 · 판정 보류 주소 묶음)는 다시 계산하지 않고
커밋된 값을 쓰며, 그 검사에 `recomputed: false` 와 원래 계산 시각(`computed_at`)을 남긴다.
화면은 그 행에 "저장된 기대값 재사용 (생성 시각 …)" 을 표시한다.

### 5. 빌드와 대조

```bash
bash deploy/build.sh
cd data-pipeline && python3 -m pytest -q && cd ..
node mockup-data/test_rules.js
node mockup-data/test_criteria_screen.js
node mockup-data/test_screen_review.js
node mockup-data/test_evidence.js
node mockup-data/test_verify.js
node mockup-data/test_live_screen.js
```

`#/verify` 에서 요약(일치·불일치·제외)과 차이 목록을 확인한다. 불일치는 숨기지 않으며,
기대값과 시스템 중 어느 쪽 규칙이 문서와 다른지 확인한 뒤 고친다. 기대값을 시스템 출력에 맞춰 고치지 않는다.

## 각 결과에 남는 출처

| 파일 | 생성 시각 | 입력 SHA-256 | 생성 코드 |
| --- | --- | --- | --- |
| `screen_review.json` `meta` | `exported_at` (변환), `source_generated_at` (보고서) | `source_sha256` (review_report.json), `raw_sources` (주소별 원문 300개 묶음) · 주소마다 `raw_source` | `generator` (export_screen_review.py SHA-256), `system_code_sha256` (보고서가 기록한 분석 코드 파일별 SHA-256) |
| `direct_evidence.json` `meta` | `source_generated_at` (검증기 결과), `exported_at` (변환) | `source_sha256` (random300_v3 results.json), `other_sources` (known_arb5_v3·controls_v3), `v6_report`, `previous_report` (v9), `previous.sources` (v2 결과 3개) | `verifier_code_sha256` (검증기 코드), `generator` (export_direct_evidence.py SHA-256) |
| `verify_expected.json` `meta` | `generated_at` · 검사마다 `computed_at` | `inputs` (레포 원본) · 검사마다 `inputs` (radius-data 원문) | `generator_sha256` (verify_expected.py SHA-256) |
| `criteria_case_results.json` `provenance` | (없음) | 캐시·증거 DB·근거 JSON 의 SHA-256 | (기록 없음 · 아래 재실행 테스트로 대신 확인) |

## 저장된 결과가 현재 코드와 어긋나면 실패하는 테스트

- `data-pipeline/test_screen_data.py` `ScreenReviewCodeVersionTest`: `screen_review.json` 의 `system_code_sha256`·`generator` 가
  현재 파일 SHA-256 과 다르면 실패하고 위 1·2 단계를 안내한다. radius-data 없이도 돈다.
- `data-pipeline/test_direct_evidence_export.py`: `direct_evidence.json` 의 `generator` 가 현재 `export_direct_evidence.py` 와 같은지,
  주소·개수·단계 일관성, 알려진 5개·대조군 주소가 가려졌는지, radius-data 가 있으면 다시 뽑은 값이 커밋된 파일과 같은지(시각 제외)를 본다.
- `data-pipeline/test_screen_data.py` `ScreenReviewSourceTest`: radius-data 가 있으면 보고서·원문에서 다시 변환해 커밋된 파일과 같은지 본다.
- `data-pipeline/test_apply_criteria.py` `test_replay_is_offline_and_matches_checked_in_outputs`: 현재 코드로 입력을 다시 적용해 `criteria_case_results.json` 과 같은지 본다.
- `data-pipeline/test_verify_expected.py`: `generator_sha256` 이 현재 `verify_expected.py` 와 같은지, 커밋된 파일이 재계산 상태인지,
  다시 실행하면 시각을 빼고 같은지(radius-data 가 있으면 주소 검사까지) 본다.
- `test_screen_data.py`·`test_verify_expected.py` 의 화면 탑재 테스트: `site/index.html` 에 실린 JSON 이 파일과 같은지 본다.

한계: `system_code_sha256` 은 `build_screen_report.py` 가 기록하는 파일 목록만 덮는다. 그 밖의 파일이 결과에 영향을 주면 잡지 못한다.
또 해시 비교는 "만든 코드와 지금 코드가 같다"만 확인하며, 레포 밖 보고서(review_report.json)를 지금 코드로 다시 만든 결과와 같은지는
1단계를 실제로 다시 돌려야 확인된다.
