# 갈래 명세: 규칙 기준선 vs 학습 모델 (F-08)

통합 때 `docs/SPEC.md`(1절 표, 2절 모듈, 4절 출력)와 `docs/USER_MANUAL.md`(2절 화면, 3절 다시 돌리기, 3.1 환경)에 나눠 넣는다. 형식은 SPEC 과 같다.
주소와 거래 해시는 `0x1234…abcd` 처럼 앞뒤만 적는다. 결과 보고서는 `data-pipeline/reports/MODEL_COMPARE.md`.

## 1. 전체 흐름에 더할 줄

| 단계 | 입력 | 처리 | 출력 | 파일 |
| --- | --- | --- | --- | --- |
| 3-3. 규칙 vs 학습 모델 | 1차·2차(1회차·2회차) 블라인드 키·라벨, 재판정 CSV, 검증기 v1·v2 예측(정답셋·300개 주소), 기존 영수증 캐시 | 예비 라벨 있는 거래마다 영수증 원문 특징 36개를 뽑고, 송신자·호출 컨트랙트 묶음 단위 5겹 교차검증으로 GBDT·로지스틱 회귀의 밖-폴드 예측을 만들어 검증기 v1·v2 와 같은 거래에서 비교 | `radius-data/model/{results.json, predictions.csv, features.csv}`, `mockup-data/model_compare.json` | `data-pipeline/model_compare.py` |

연결: 최종 라벨은 `evaluate_answer_set.build_rows` 를 그대로 쓴다. 영수증은 `direct_evidence.Source(offline=True)` 로 기존 캐시에서만 읽는다. 검증기 출력(상태·근거·사유)은 특징에 넣지 않고, 비교 대상과 갈린 거래의 설명에만 쓴다.

## 2. `data-pipeline/model_compare.py` (버전 `model-compare-v1`)

레포 밖 `radius-data/` 의 입력을 읽어 비교 결과를 만든다. 네트워크 요청을 하지 않는다. numpy·scikit-learn 이 필요하고, `lightgbm` 은 import 되면 쓴다(6절).

| 상수 | 값 | 뜻 |
| --- | --- | --- |
| `CACHES` | `answer_set/raw`, `direct_evidence/cache` | 영수증을 찾는 기존 캐시 (앞에서부터) |
| `BLIND_RUNS` | `blind_v2`, `blind_v2_run1` | 1차 다음에 읽는 2차 판정 실행 (읽는 순서). 2차 1회차를 읽은 뒤 v2 의 `native_outflow_as_cost` 를 고쳤으므로, 검증기를 고정한 뒤의 2회차를 먼저 읽는다 |
| `SEEDS` | 0, 1, 2, 3, 4 | 교차검증 나누기 시드. 보고 값은 0, 나머지는 F1 범위만 |
| `N_SPLITS` | 5 | 폴드 수 |
| `BOOTSTRAP` | 1000 | F1 구간용 묶음 부트스트랩 횟수 (난수 시드 0) |
| `THRESHOLD` | 0.5 | 이 확률 이상이면 아비트라지 |
| `LGBM_PARAMS` | learning_rate 0.05, n_estimators 200, num_leaves 15, min_child_samples 10, n_jobs 1, deterministic | LightGBM 설정 (고정, 탐색 안 함) |
| `GBDT_PARAMS` | learning_rate 0.05, max_iter 200, max_leaf_nodes 15, min_samples_leaf 10 | sklearn 대체 구현 설정 |
| `LOGIT_PARAMS` | C 1.0, max_iter 5000 | 로지스틱 회귀 (`StandardScaler` 뒤) |
| `FEATURES` | 이름 → 쉬운 설명 36개 | 화면·보고서에 그대로 쓰는 특징 목록 |
| `SUBSETS` | `answer_set`, `answer_set_not_adjudicated`, `all` | 지표를 따로 내는 거래 묶음 |
| `CAUSES` | (검증기 쪽, 모델 양성 여부, 라벨 양성 여부) → 문장 | 갈린 거래의 원인 묶음 이름 |

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `labelled_transactions(data, exclude=())` | radius-data 경로, 뺄 실행 이름 | 거래 dict 목록 (`tx_hash`, `run`, `source`, `label`, `adjudicated`, `hold_reason`, `v2`, `v1`) | 1차는 `evaluate_answer_set.build_rows`(재판정 우선)로, 2차 두 실행(`BLIND_RUNS`)은 라벨러 값으로. 여러 실행에 있는 거래는 먼저 읽은 실행 값(1차 → 2회차 → 1회차). 키 파일이 없는 실행은 건너뛴다. `exclude` 는 민감도용. `unclear` 도 돌려준다 |
| `receipt_features(receipt)` | 영수증 dict | 특징 dict (`FEATURES` 의 키) | 영수증 필드와 로그만 읽는다. 주체 = `subject_of`(송신자 + 공개 라우터가 아닌 호출 컨트랙트). 이벤트 구분은 `classify_logs`, 순증감은 `net_deltas`+`wrap_adjusted`. "처음 내보낸 토큰을 받기도 했나"는 로그 순서를 보지 않는다(중첩 콜백) |
| `slog(x)` | 수 | 수 | `sign(x)·log(1+|x|)`. 모델 입력은 모든 특징에 이것을 씌운다 |
| `matrix(feature_rows)` | 특징 dict 목록 | 2차원 목록 | `FEATURE_NAMES` 순서 |
| `receipts(data, hashes)` | 경로, 해시 목록 | `{해시: 영수증}` | `CACHES` 를 차례로 오프라인 조회(SHA-256 확인). 어디에도 없으면 종료 |
| `operator_groups(pairs)` | `(송신자, 호출 대상)` 목록 | 묶음 id 목록 | 송신자와 호출 대상을 잇는 연결 요소. `PUBLIC_ROUTERS`·`ENTRYPOINTS`·빈 호출 대상은 잇지 않는다. id 는 묶음에서 가장 작은 주소 |
| `ratio(k, n)` | | `{k, n, value, ci}` | `evaluate_answer_set.ratio` 를 그대로 가져다 쓴다 (Wilson 95%) |
| `scores(pred, truth)` | bool 목록 둘 | `n`, `positives`, `tp`, `fp`, `fn`, `precision`, `recall`, `f1` | |
| `bootstrap_f1(preds, truth, groups, rng, reps)` | 방법별 예측, 정답, 묶음, 난수 | (방법별 F1 표본, 방법별 95% 구간) | 묶음을 복원 추출. 같은 표본으로 방법 간 짝지은 차이도 계산 |
| `overlap(a, b)` | 구간 둘 | bool | 하나라도 없으면 False |
| `verdict(a, b, name_a, name_b)` | 두 방법의 지표 | `{precision, recall, f1: 문장}` | 95% 구간이 겹치면 "차이 없음", 안 겹치면 높은 쪽 이름. 분모가 0 이면 "비교 불가" |
| `gbdt(choice="auto")` | `auto`/`lightgbm`/`sklearn` | (구현 이름과 버전, 시드 → 모델 함수) | `auto` 는 LightGBM 을 import 해 보고 실패하면 `HistGradientBoostingClassifier`. `lightgbm` 인데 import 가 안 되면 종료 |
| `alternative_gbdt(impl)` | 쓰고 있는 구현 이름 | (다른 구현 이름, 모델 함수) 또는 None | LightGBM 이면 sklearn, sklearn 이면 LightGBM(import 안 되면 None). 시드 0 폴드에서만 돌려 `gbdt_alt` 로 싣는다 |
| `logit(seed)` | 시드 | sklearn 파이프라인 | `StandardScaler` + `LogisticRegression` |
| `folds(y, groups, seed, n_splits=5)` | 라벨, 묶음, 시드 | 행별 폴드 번호 | `StratifiedGroupKFold(shuffle=True)`. 한 묶음은 한 폴드 |
| `out_of_fold(X, y, fold, make, seed, importance=False)` | 입력, 라벨, 폴드, 모델 함수 | (밖-폴드 확률, 특징 중요도 또는 None) | 폴드마다 나머지로 학습해 그 폴드를 예측. 중요도는 평가 폴드에서 `permutation_importance(scoring="average_precision", n_repeats=10)` 의 폴드 평균 |
| `logit_coefficients(X, y, seed=0)` | | 계수 목록 | 전체로 학습한 로지스틱 회귀의 표준화 계수 (읽기용) |
| `compare(rows, feats, seeds=SEEDS, gbdt_choice="auto")` | 거래(`unclear` 뺀, `run`·`sender`·`to`·`v2_reasons` 포함), 특징 | 결과 dict (4절) | 시드마다 교차검증, 시드 0 으로 부분집합별 지표·짝 비교·보류 분석·중요도·갈린 거래. 다른 GBDT 구현이 import 되면 같은 시드 0 폴드로 `gbdt_alt` 도 계산한다. 시드별로 모델 정밀도가 v2 와 구간이 겹치는지 적는다 |
| `run(data, gbdt_choice="auto", exclude=())` | 경로 | (거래, 특징, 결과) | 위를 이어 실행하고 실행 정보(버전, 시각, 구현, 설정, 뺀 실행, 라벨 수)를 붙인다 |
| `screen_view(result)` | 결과 | 화면용 dict | 전체 해시·주소를 빼고 갈린 거래의 해시를 `mask_tx` 로 가린다 |
| `write_outputs(out_dir, rows, feats, result, generated_from)` | | 파일 3개 | `results.json`(전체 해시 포함), `predictions.csv`, `features.csv` |
| `main()` | 명령행 | 파일 | 아래 CLI |

판정 규칙:

- 라벨 양성 = `arbitrage`. 음성 = `not_arbitrage`·`lp_redemption`·`liquidation`. `unclear` 는 뺀다.
- 검증기 양성 = `arbitrage_validated`. **보류(`hold`)는 양성이 아니다**(재현율에서 놓친 것으로 센다). 보류만 따로 본 값은 결과의 `hold`.
- 모델 양성 = 밖-폴드 확률 ≥ 0.5.
- 여러 판정 실행에 있는 거래 = 먼저 읽은 실행의 라벨(1차 → 2차 2회차 → 2차 1회차). 현재 자료에서는 겹치는 거래의 라벨이 모두 같다.
- 차이 판정 = 두 방법의 95% 구간(정밀도·재현율은 Wilson, F1 은 묶음 부트스트랩)이 겹치면 "차이 없음".

CLI:

```
python3 data-pipeline/model_compare.py [--data <radius-data>] [--out <radius-data>/model]
    [--screen mockup-data/model_compare.json | -] [--gbdt auto|lightgbm|sklearn] [--exclude-run blind_v2_run1]
```

| 인자 | 기본값 | 뜻 |
| --- | --- | --- |
| `--data` | 저장소 옆 `radius-data` | 입력 폴더. 워크트리에서는 직접 준다 |
| `--out` | `<data>/model` | 전체 결과 폴더 (레포 밖) |
| `--screen` | `mockup-data/model_compare.json` | 가린 화면 파일. `-` 면 쓰지 않음 |
| `--gbdt` | `auto` | GBDT 구현 선택 |
| `--exclude-run` | 없음 | `BLIND_RUNS` 중 뺄 실행 (여러 번 줄 수 있음). 민감도 확인용이고 화면 파일에는 쓰지 않는다 |

## 3. 시험 (`data-pipeline/test_model_compare.py`, 네트워크 없음)

| 시험 | 확인하는 것 |
| --- | --- |
| `FeatureTests` | 만든 영수증(두 풀 순환)의 특징 값, 로그 순서를 뒤집어도 복귀를 찾는지, 공개 라우터 호출이면 컨트랙트 쪽 순증감이 0 인지, 실패·빈 거래 |
| `GroupAndMetricTests` | 라우터로는 묶음이 이어지지 않음, 한 묶음이 두 폴드에 걸치지 않음, 정밀도·재현율·F1, 구간 겹침 판정, 분모 0 |
| `CompareTests` | 장난감 자료로 끝까지 실행: 결과 모양(다른 구현이 있으면 `gbdt_alt` 와 그 짝 비교, 시드별 정밀도), 다른 구현이 정말 다른 구현인지, 규칙 지표가 단순 집계와 같음, 갈린 거래가 정말 규칙≠GBDT 인지, 화면용 출력에 전체 주소가 없고 `run` 이 있음 |
| `LabelMergeTests` | 임시 폴더의 작은 입력으로 재판정 우선, 여러 실행 중복 시 먼저 읽은 실행 값, 2차 두 실행의 라벨·집합·검증기 상태 연결, `exclude` |
| `ScreenFileTests` | 커밋한 `model_compare.json` 에 전체 주소·해시가 없음, 정답셋 v1·v2 숫자가 `answer_set_eval.json` 의 `versions` 와 같음(46/46, 46/71 등), 라벨 출처 문구(1회차 포함), 구현 이름 기록, 판정 실행 3개가 모두 들어 있고 뺀 실행이 없음 |

numpy·scikit-learn 이 없으면 폴드·부트스트랩·모델이 필요한 시험(`CompareTests` 전체, 폴드·부트스트랩 시험 2개)은 건너뛰고 나머지는 표준 라이브러리로 돈다.

화면 시험은 `mockup-data/test_model.js`(실제 `model_compare.json` 으로 그리기, 숫자·문구·가림 확인).

## 4. 출력 `model_compare.json` (화면 `#/model` 입력)

예비 라벨 기준이다. 전체 주소·해시는 싣지 않는다.

| 키 | 담은 내용 |
| --- | --- |
| `version`, `generated_at`, `network_requests` | `model-compare-v1`, 생성 시각, 0 |
| `labels_source` | "독립 판정 에이전트 라벨(1차 328건 + 2차 2회차 300건 + 2차 1회차 300건) + 1차 재판정 58건. 사람 라벨 아님" |
| `gbdt_implementation`, `gbdt_alt_implementation`, `logit_implementation`, `params` | 실제 쓴 구현과 버전(다른 구현이 없으면 `gbdt_alt_implementation` 은 null), 기준 구현 설정값 |
| `excluded_runs` | 뺀 판정 실행 (화면 파일은 `[]`) |
| `rows`, `positives`, `unclear_excluded`, `label_counts`, `set_counts` | 평가 거래 수(782), 아비트라지 수(473), 뺀 `unclear` 수(15), 라벨별·실행:집합별 수 |
| `groups`, `largest_group`, `n_splits`, `seeds`, `threshold` | 묶음 수(117), 가장 큰 묶음 거래 수(103), 폴드 수, 시드, 판정 확률 |
| `subsets.<이름>` | `text`, `n`, `groups`, `positives`, `methods.<v2|v1|gbdt|logit|gbdt_alt>`(`tp`·`fp`·`fn`, `precision`·`recall` = `{k,n,value,ci}`, `f1`, `f1_ci`), `pairs.<a_vs_b>`(`f1_diff`, `f1_diff_ci`, `verdict`. `gbdt_alt_vs_v2` 는 다른 구현이 있을 때만), `seed_f1.<gbdt|logit>`(시드별 F1, 최소·최대, 시드별 정밀도 `precision` = `[k, n]`, v2 정밀도와 구간이 겹치는지 `precision_overlaps_v2`) |
| `hold` | v2 보류 거래 수, 그중 아비트라지 수, 보류 안에서 `gbdt`·`logit` 의 `scores`, v2 가 판단한 거래의 정확도 `v2_decided_accuracy` |
| `importance` | 특징별 `feature`, `text`, `gbdt_drop`, `logit_drop`, `logit_coef` (GBDT 중요도 순) |
| `top_features` | 중요도 상위 6개 이름 (갈린 거래에 값을 싣는 특징) |
| `disagreements` | v2 와 GBDT 가 갈린 거래: `tx`(가린 해시), `run`(판정 실행), `source`, `label`, `v2`, `v1`, `gbdt_prob`, `logit_prob`, `right`(`rule`/`model`), `cause`, `v2_reasons`, `hold_reason`(재판정 이유 분류), `features`(상위 특징 값) |
| `disagreement_causes`, `disagreement_v2_reasons` | 원인 묶음별 건수, 검증기 사유 코드별 건수 |
| `features` | 특징 이름 → 쉬운 설명 |
| `generated_from` | 입력 파일 SHA-256 (1차 키·라벨, 재판정, 예측, 300개 주소 결과, 후보, 2차 두 실행 키·라벨 `blind_v2_key`·`blind_v2_labels`·`blind_v2_run1_key`·`blind_v2_run1_labels`) |

`radius-data/model/results.json` 은 같은 내용에 전체 해시(`disagreements[].tx_hash`)를 담는다. `predictions.csv` 는 거래별 `tx_hash, run, source, label, adjudicated, sender, to, group, fold, v2, v1, gbdt_prob, logit_prob, gbdt_alt_prob`(다른 구현이 없으면 빈 칸), `features.csv` 는 거래별 원시 특징 값이다.

## 5. 화면 `#/model` (사용법, USER_MANUAL 2절에 넣을 것)

옆 메뉴 "주소 검사" 아래 **규칙 vs 학습 모델** 로 연다. 저장된 결과 조회이고 새 분석이 아니다.

| 구역 | 보는 법 |
| --- | --- |
| 무엇이 다른가 | 규칙은 거래마다 근거 로그를 보여 주고 근거가 모자라면 보류한다. 모델은 영수증 숫자로 확률만 내고, 판단 이유는 특징 중요도(전체 평균)로만 보여 준다. 보류는 아비트라지 아님으로 센다 |
| 위 숫자 4개 | 정답셋에서 규칙 v2 와 GBDT 의 정밀도·재현율과 95% 구간 |
| 한 줄 요약 | 정답셋 GBDT ↔ v2 의 재현율·정밀도·F1 판정 문구를 결과 파일에서 그대로 옮긴다. 정밀도 판정이 시드에 따라 갈리면 "경계에 있다"와 안 겹친 시드 수, 다른 구현의 판정을 덧붙인다 |
| 부분집합 표 3개 | 정답셋 / 재판정 58건 밖 / 전체. 방법별(다른 GBDT 구현 줄 포함) 정밀도·재현율·F1 과 구간, 맞게 잡음·잘못 잡음·놓침. 아래 줄은 짝 비교 판정("차이 없음" = 95% 구간 겹침)과 시드별 F1 범위 |
| 규칙이 보류한 거래에서 모델은 | 보류 거래 중 모델이 찾은 아비트라지와 잘못 잡은 수 |
| 모델이 많이 쓴 특징 | 막대 = GBDT 에서 그 특징을 섞었을 때 평균 정밀도가 떨어진 정도 |
| 갈린 거래 | 원인 묶음을 펼치면 거래(가린 해시), 판정 실행·집합, 예비 라벨, 검증기 v2 상태, GBDT 확률, 맞은 쪽 |
| 한계 | 예비 라벨, 표본 기울기, 2차 1회차를 읽고 v2 를 고친 점, F-08 의 "같은 입력 특징"과 다른 점, 토큰 순증감 범위, 고정 설정값 |

다시 만들기 (USER_MANUAL 3.6 에 넣을 것): `python3 data-pipeline/model_compare.py --data <radius-data>` 후 `bash deploy/build.sh`. 네트워크·키가 필요 없다. lightgbm 이 없으면 같은 명령이 sklearn 대체 구현으로 돌고, 화면의 GBDT 숫자는 보고서 10절의 sklearn 값이 된다("다른 구현" 줄은 생기지 않는다). `pip install lightgbm` 뒤 다시 돌리면 LightGBM 값이 나온다.

## 6. 환경 (USER_MANUAL 3.1 표에 고칠 것)

이 갈래가 파이프라인에 처음 표준 라이브러리 밖 패키지를 들였다. USER_MANUAL 3.1 의 "파이프라인은 표준 라이브러리만 씁니다"를 "`model_compare.py` 만 아래 패키지를 쓰고, 나머지는 표준 라이브러리만 씁니다"로 고치고 아래 줄을 더한다.

| 항목 | 내용 |
| --- | --- |
| numpy, scikit-learn | `model_compare.py` 에만 필요하다. numpy 2.4.0, scikit-learn 1.8.0 에서 확인했다. 없으면 `model_compare.py` 는 돌지 않고, 그 시험 중 모델이 필요한 것은 건너뛴다 |
| lightgbm (선택) | 있으면 GBDT 기준 구현으로 쓰고, 없으면 sklearn `HistGradientBoostingClassifier` 를 쓴다. 4.7.0 에서 확인했다. 결과 파일 `gbdt_implementation` 에 실제 구현이 적힌다 |
