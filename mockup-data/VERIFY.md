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
python3 data-pipeline/validate_screen_review.py \
  --report radius-data/random300/deliverables-v6/review_report.json \
  --raw-dir radius-data/random300/selected-v4/raw \
  --output radius-data/random300/deliverables-v6/검증결과.json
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
```

원문을 새로 받으려면 `--offline` 을 빼고 키를 준다 (워크트리에서는 `RADIUS_ENV_FILE=<원래 체크아웃>/.env`).
종료 블록은 `--to-block` 으로 고정되어 있어(기본 53,182,362) 같은 요청은 캐시를 다시 쓴다.

1단계 보고서에 검증 결과를 반영할 때만 `build_screen_report.py ... --direct-evidence radius-data/direct_evidence/<run>/results.json` 을 붙인다.
이 입력이 있어야 `arbitrage_episode`·`arbitrage_strong` 단계가 열린다. 위 1단계 기본 명령은 이 입력 없이 돌리며, 결과는 검증기 도입 전과 같다
(2026-11-09 재생성 비교: `review_report.json` 은 생성 시각과 코드 해시만 다름).

### 2. 화면용 주소 검사 결과 (`mockup-data/screen_review.json`)

```bash
python3 mockup-data/export_screen_review.py radius-data/random300/deliverables-v6/review_report.json
```

보고서 옆 `*/raw/<주소>.json` 중 보고서의 `source_sha256` 과 같은 원문에서 근거 거래의 블록·시각·토큰 수량·원문 위치를 읽는다.
원문이 없거나 해시가 다르면 멈춘다.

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
node mockup-data/test_verify.js
```

`#/verify` 에서 요약(일치·불일치·제외)과 차이 목록을 확인한다. 불일치는 숨기지 않으며,
기대값과 시스템 중 어느 쪽 규칙이 문서와 다른지 확인한 뒤 고친다. 기대값을 시스템 출력에 맞춰 고치지 않는다.

## 각 결과에 남는 출처

| 파일 | 생성 시각 | 입력 SHA-256 | 생성 코드 |
| --- | --- | --- | --- |
| `screen_review.json` `meta` | `exported_at` (변환), `source_generated_at` (보고서) | `source_sha256` (review_report.json), `raw_sources` (주소별 원문 300개 묶음) · 주소마다 `raw_source` | `generator` (export_screen_review.py SHA-256), `system_code_sha256` (보고서가 기록한 분석 코드 파일별 SHA-256) |
| `verify_expected.json` `meta` | `generated_at` · 검사마다 `computed_at` | `inputs` (레포 원본) · 검사마다 `inputs` (radius-data 원문) | `generator_sha256` (verify_expected.py SHA-256) |
| `criteria_case_results.json` `provenance` | (없음) | 캐시·증거 DB·근거 JSON 의 SHA-256 | (기록 없음 · 아래 재실행 테스트로 대신 확인) |

## 저장된 결과가 현재 코드와 어긋나면 실패하는 테스트

- `data-pipeline/test_screen_data.py` `ScreenReviewCodeVersionTest`: `screen_review.json` 의 `system_code_sha256`·`generator` 가
  현재 파일 SHA-256 과 다르면 실패하고 위 1·2 단계를 안내한다. radius-data 없이도 돈다.
- `data-pipeline/test_screen_data.py` `ScreenReviewSourceTest`: radius-data 가 있으면 보고서·원문에서 다시 변환해 커밋된 파일과 같은지 본다.
- `data-pipeline/test_apply_criteria.py` `test_replay_is_offline_and_matches_checked_in_outputs`: 현재 코드로 입력을 다시 적용해 `criteria_case_results.json` 과 같은지 본다.
- `data-pipeline/test_verify_expected.py`: `generator_sha256` 이 현재 `verify_expected.py` 와 같은지, 커밋된 파일이 재계산 상태인지,
  다시 실행하면 시각을 빼고 같은지(radius-data 가 있으면 주소 검사까지) 본다.
- `test_screen_data.py`·`test_verify_expected.py` 의 화면 탑재 테스트: `site/index.html` 에 실린 JSON 이 파일과 같은지 본다.

한계: `system_code_sha256` 은 `build_screen_report.py` 가 기록하는 파일 목록만 덮는다. 그 밖의 파일이 결과에 영향을 주면 잡지 못한다.
또 해시 비교는 "만든 코드와 지금 코드가 같다"만 확인하며, 레포 밖 보고서(review_report.json)를 지금 코드로 다시 만든 결과와 같은지는
1단계를 실제로 다시 돌려야 확인된다.
