# 검토 루프 (확장 G): 사람 라벨을 사이트에서 남기고 평가에 반영한다

기준 커밋 `aa50291`. SPEC.md 와 같은 형식이다. 통합할 때 SPEC.md 2절(모듈)·3절(파라미터)·4절(데이터 형식), USER_MANUAL.md 2절(화면)·3.6절(다시 만들기)·4절(라벨 작성법)에 나눠 넣는다.
결과와 검토자용 목록은 `data-pipeline/reports/REVIEW_LOOP.md` 에 있다.

## 1. 흐름

```
정답셋 184건 + 예비 라벨 -> 층화 무작위 30건(review_items.py) -> 화면 #/review(블라인드) -> POST /api/review 또는 CSV
  -> GET /api/review/export(CSV) -> evaluate_answer_set.py --human-labels -> answer_set_eval.json 의 human_review
```

| 단계 | 입력 | 처리 | 출력 | 파일 |
| --- | --- | --- | --- | --- |
| 1. 검토 대상 고르기·해석 | 정답셋 키·독립 라벨·재판정(`evaluate_answer_set.load_inputs`), 정답셋 원문 캐시 | 예비 라벨 세 층에 비례 배분해 30건을 고르고, 영수증·블록 원문에서 토큰 이동·스왑 순서·가스비·이벤트를 뽑는다. 판정은 하지 않는다 | `mockup-data/review_items.json`, `radius-data/review/{review_list.csv, review_key.json, run.json, cache/}` | `data-pipeline/review_items.py` |
| 2. 라벨 남기기 | `review_items.json` | 검토자가 거래를 보고 라벨을 고른다. 저장 전에는 검증기 판단·예비 라벨을 그리지 않는다 | 서버 기록 1줄 또는 브라우저의 확정 기록 | `mockup-data/app/js/76-review.js` |
| 3. 저장 | 라벨 1건(JSON) | 토큰·입력 검증 후 그날 파일 끝에 한 줄 추가 | `site-server/state/reviews/<UTC 날짜>.jsonl` | `site-server/server.py`, `data-pipeline/review_labels.py` |
| 4. 내보내기 | 저장된 기록 전체 | CSV 로 바꾼다 | CSV (`review_labels.COLUMNS`) | `server.py` `GET /api/review/export`, 화면의 'CSV 내려받기' |
| 5. 평가 반영 | CSV | 사람 라벨을 최우선으로 쓰고, 예비 라벨과의 일치율·kappa, 사람 라벨만의 정밀도·재현율을 낸다 | `answer_set_eval.json` 의 `human_review` | `data-pipeline/evaluate_answer_set.py` |

## 2. 모듈별 명세

### 2.1 `data-pipeline/review_labels.py` (라벨 기준 `label-guide-v1`)

서버·화면 CSV·평가가 함께 쓰는 라벨 형식이다. 표준 라이브러리만 쓴다.

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `guide_sha256()` | | 문자열 | `docs/LABEL_GUIDE.md` 의 SHA-256. 테스트가 `GUIDE_SHA256` 과 같은지 본다(문서를 고치면 버전을 함께 올리게 한다) |
| `flag(value)` | 값 | 0, 1 또는 `None` | 0, 1, 불리언, `"0"`, `"1"` 만 받는다 |
| `validate(body)` | 요청 본문 dict | (기록, `None`) 또는 (`None`, 오류 문구) | 아래 입력 규칙. 기록 키는 `id, tx_hash, label, liquidation, flash_loan, note, labeler, guide_version` |
| `to_csv(records)` | 기록 목록 | CSV 문자열 | `COLUMNS` 순서, 없는 열은 빈칸. `=`, `+`, `-`, `@` 로 시작하는 셀은 앞에 `'` 를 붙인다(`csv_cell`, 엑셀 수식 방지) |
| `read_csv(path)` | CSV 경로 | (올바른 기록, 버린 행 `[(줄, 이유)]`) | UTF-8 로 읽고(BOM 무시), 안 되면 cp949(엑셀 한글판 기본 저장 형식)로 다시 읽는다. `note`·`labeler` 앞에 `to_csv` 가 붙인 `'` 를 뗀다(`plain_cell`). `tx_hash`·`label`·`labeler` 열이 없으면 `ValueError`. `guide_version` 이 비면 현재 판으로 본다. 각 행에 `validate` 를 적용한다 |
| `resolve(records)` | 기록 목록 | (`{tx_hash: {label, liquidation, flash_loan, labelers, records}}`, `{tx_hash: {검토자: 라벨}}`) | 검토자마다 가장 늦은 기록(`reviewed_at`, 같으면 파일에서 뒤의 행)을 쓴다. 검토자들의 라벨이 모두 같으면 그 라벨, 다르면 충돌로 두고 쓰지 않는다. 청산·플래시론 표시는 검토자 중 하나라도 1이면 1 |

입력 규칙 (`validate`):

| 키 | 규칙 | 어기면 |
| --- | --- | --- |
| `tx_hash` | 앞뒤 공백을 지운 뒤 소문자 `0x` + 16진수 64자 | 400 "거래 해시는…" |
| `id` | 비어 있거나 `[A-Za-z0-9_-]` 16자 이하 (화면은 `AS###`) | 400 |
| `label` | `arbitrage`, `not_arbitrage`, `liquidation`, `lp_redemption`, `unclear` | 400 |
| `liquidation`, `flash_loan` | `flag` 가 받는 값 (없으면 0) | 400 |
| `note` | `\r\n`·`\r` 을 `\n` 으로 바꾼 뒤(엑셀이 다시 저장한 CSV) 500자 이하, 줄바꿈·탭 말고 제어 문자 없음, UTF-8 로 쓸 수 없는 글자(짝 없는 서로게이트) 없음. `unclear` 이면 비어 있으면 안 됨 | 400 "메모는 500자 이하…" 또는 "메모에 쓸 수 없는 글자…" |
| `labeler` | 앞뒤 공백을 지운 뒤 1~40자, 제어 문자·줄바꿈·탭·UTF-8 로 쓸 수 없는 글자 없음 (화면 `rvCheck` 와 같은 규칙) | 400 |
| `guide_version` | `GUIDE_VERSION` 과 같음 | 400 "라벨 기준 문서가 바뀌었습니다…" |

CSV 열 (`COLUMNS`): `id, tx_hash, label, liquidation, flash_loan, note, labeler, reviewed_at, guide_version, record_id, channel`. 앞 7개는 `answer_set/label_sheet.csv` 와 이름이 같다. `channel` 은 `server`(서버에 저장) 또는 `browser`(화면에서 CSV 용으로 확정).

### 2.2 `data-pipeline/review_items.py` (버전 `review-items-v1`)

| 함수 | 입력 | 출력 | 설명 |
| --- | --- | --- | --- |
| `group_of(label)` | 예비 라벨 | `arbitrage`, `not_arbitrage`, `other` | `other` = `lp_redemption`·`liquidation`·`unclear` |
| `quotas(sizes, n)` | 층별 크기, 뽑을 수 | 층별 수 | 크기에 비례, 최대 잉여 방식. 잉여가 같으면 `GROUPS` 순서 |
| `choose(rows, n=30, seed=SEED)` | `evaluate_answer_set.build_rows` 의 `answer_set` 행 | (화면 순서 행, 층별 `{pool, picked}`) | 층마다 해시 순으로 정렬한 뒤 `random.Random(seed).sample`. 순서는 `seed+1` 로 섞는다. 검증기 상태는 쓰지 않는다 |
| `abi_string(result)` | `symbol()` 응답 | 문자열 또는 `None` | ABI string 또는 bytes32. 인쇄 가능한 24자 이하만 |
| `token_meta(src, token)` | 원문 접근, 토큰 | `{symbol, decimals}` | 고정 블록 `TO_BLOCK` 의 `eth_call`. 읽지 못하면 `None`(화면은 원시 단위로 보인다). 네이티브 ETH(`0x0`)는 ETH, 18 |
| `ReviewSource(read_only, cache, transport=None, offline=False)` | 읽기 전용 캐시 폴더 목록, 이 갈래 캐시 폴더 | 객체 (`call`, `requests`) | 기존 캐시(`answer_set/raw`, `direct_evidence/cache`)를 `direct_evidence.Source(offline=True)` 로 먼저 찾고, 없으면 `<out>/cache` 에서 찾거나 요청해 바이트 그대로 저장한다 |
| `item(verifier, tx_hash, private=frozenset())` | `direct_evidence.Verifier`, 거래 해시, 가릴 주소 | (해석 자료, 토큰 집합, 나온 주소 집합) | 아래 4.1 의 `items[]` 에서 `n`, `id`, `reveal` 을 뺀 것. 스왑 해석은 `Verifier.decode_swaps`·`decode_vault_swaps`, 로그 분류는 `classify_logs` 를 그대로 쓴다. 순환·근거·상태는 계산하지 않는다 |
| `private_addresses(data)` | radius-data | 주소 집합 | `known_arb5/addresses.txt`, `controls_*.txt`, `targets_*known_arb5*`·`*controls*` 의 주소·EOA, `known_arb5(_v2)/results.json` 의 EOA·호출 컨트랙트. 공개 라우터·WETH·USDC 는 뺀다 |
| `build(data, src, n=N, seed=SEED, progress=print)` | | (화면 자료, 검토 키, 검토 목록 행, 요약) | |
| `main()` | 명령행 | 파일 | 아래 CLI |

CLI: `python3 data-pipeline/review_items.py --out DIR [--data radius-data] [--items mockup-data/review_items.json] [--n 30] [--seed 20261114] [--offline]`.
`--data` 를 주지 않으면 저장소 위쪽 폴더에서 `radius-data/answer_set` 을 찾는다(워크트리에서도 원래 체크아웃의 것을 쓴다). 온라인은 `live_screen.Transport`(지수 대기 재시도)를 0.25초 간격으로 쓰고 키는 `ALCHEMY_API_KEY` 또는 `RADIUS_ENV_FILE`.
출력: `<out>/review_list.csv`(검토자용: `n, id, tx_hash, block, basescan_url` + 빈 라벨 칸. 채우면 그대로 `--human-labels` 입력이 된다), `<out>/review_key.json`(`n, id, blind_id, tx_hash, stratum, group, preliminary, preliminary_source, verifier`), `<out>/run.json`(오프라인이면 `run_offline.json`: `new_requests`, `cache_requests_by_method`, `items_sha256`, `strata`, `masked_private`), `<out>/cache/responses/`.

### 2.3 `site-server/server.py` 검토 라벨 API

| 요청 | 응답 |
| --- | --- |
| `GET /api/review/status` | `200 {enabled, used, limit, guide_version}`. `enabled` 는 토큰이 설정됐는지, `used` 는 오늘(UTC) 저장 건수. 토큰 없이 부른다 |
| `POST /api/review` | 토큰 확인(서버에 없으면 `503 {disabled: true, error}`, 헤더 `X-Review-Token` 이 다르면 `401`) → `Content-Length` 없음 `411`, 4096 바이트 초과 `413` → JSON 아님 `400` → `validate` 실패 `400 {error}` → 오늘 한도면 `429 {quota: true}` → 한 줄 추가 후 `201 {ok, record_id, reviewed_at}` |
| `GET /api/review/export` | 토큰 확인(503/401 같음) → `200` `text/csv`, 저장된 기록 전체(`to_csv`). 검토자 이름이 들어 있어 토큰을 요구한다 |

| 함수 | 설명 |
| --- | --- |
| `review_token()` | `REVIEW_TOKEN` 환경 변수, 없으면 `ENV_FILE`(`RADIUS_ENV_FILE`, 없으면 `<레포>/.env`)의 `REVIEW_TOKEN=` 줄. 없으면 빈 문자열. 값은 응답·기록·로그에 남기지 않는다 |
| `review_used(day=None)` | 그날 파일의 줄 수 |
| `review_append(record)` | 잠금 안에서 한도 확인 후 `reviewed_at`(서버 UTC 초), `record_id`(UUID4), `channel="server"` 를 붙여 `state/reviews/<UTC 날짜>.jsonl` 끝에 한 줄을 쓴다. 파일을 덮어쓰거나 지우는 코드는 없다 |
| `review_records()` | 모든 날짜 파일의 기록(파일 이름 순, 줄 순) |
| `Handler.review_auth()` | 토큰 비교는 `hmac.compare_digest`(타이밍 안전) |

### 2.4 `mockup-data/app/js/76-review.js` (화면 `#/review`, `#/review/R01`~`R30`)

| 함수 | 설명 |
| --- | --- |
| `rvUnits(raw, dec)` | 원시 수량을 자르지 않은 소수로. 자릿수를 모르면 원시 단위 |
| `rvLoad()`, `rvKeep(s, quiet)` | 브라우저 저장소 `radius-review-v1` = `{name, drafts, done, exported}`. 초안·확정 기록과 내려받은 기록 표시(`exported[tx]` = 내려받은 기록의 `reviewed_at`)만 둔다. 토큰은 두지 않는다. `quiet` 이면 저장 실패 알림을 띄우지 않는다(자동 초안용) |
| `rvUnsent(s)` | 'CSV 용으로 확정'했지만 아직 내려받지 않은 기록 수. 목록 경고, 확정 알림, 비교 화면의 내려받기 단추에 쓴다 |
| `rvCheck(f)` | 서버 `validate` 와 같은 규칙으로 폼 값을 검사 (메모·이름의 제어 문자, 짝 없는 서로게이트, 이름의 탭 포함) |
| `rvBody(it, f)` | `POST /api/review` 본문 |
| `rvCsv(records)` | `review_items.json` 의 `columns` 순서 CSV. `=`, `+`, `-`, `@` 로 시작하는 셀 앞에 `'` (`review_labels.to_csv` 와 같음) |
| `rvDownload()` | 확정 기록 전체를 CSV 로 내려받고 `exported` 에 표시한다 |
| `rvTxHtml(it)` | 거래 요약·스왑 순서·토큰 이동·이벤트·보낸 쪽 순변화 |
| `rvFormHtml(it, f)` | 라벨 폼 (네 조건·판정 순서 요약 포함) |
| `rvRevealHtml(it, rec)` | 저장한 뒤의 비교: 내 라벨 · 예비 라벨(출처) · 검증기 판단. 아비트라지 / 아님 / 판단 불가 세 갈래로 같음·다름 표시 |
| `rvItemHtml(it, s)` | 확정 기록이 없으면 `rvTxHtml + rvFormHtml`, 있으면 `rvTxHtml + rvRevealHtml`. 확정 전 HTML 에는 `reveal` 값이 들어가지 않는다 |
| `rvSend(it, local)` | `local` 이면 `channel=browser` 로 확정. 아니면 토큰을 헤더에 넣어 `POST /api/review`, 201 이면 `channel=server` 로 확정, 그 밖은 오류 문구와 'CSV 용으로 확정' 안내 |
| `renderReview(n)` | `n` 이 없으면 목록(사용 순서, 이름·토큰 입력, 서버 상태, CSV 내려받기, 내려받지 않은 기록 경고, 30행), 있으면 그 거래. 폼에 입력할 때마다(`input`·`change`) 초안을 조용히 저장해, 창 크기 변경·글꼴 로드로 화면을 다시 그려도(`99-boot.js`) 값이 남는다 |

공유 파일 변경: `00-core.js` 사이드바 한 줄, `10-router.js` 경로 한 줄, `build_mockup.py` 두 줄(`data["review"]`, 단일 템플릿 story.html 에는 싣지 않음).

### 2.5 `data-pipeline/evaluate_answer_set.py` 추가분 (`--human-labels`)

| 함수 | 변경 |
| --- | --- |
| `load_inputs(..., human_labels=None)` | CSV 를 `review_labels.read_csv` → `resolve` 로 읽어 `inp["human"] = {labels, conflicts, records, rejected}`, 경로 표에 `human_labels` 추가. 주지 않으면 예전과 같다 |
| `build_rows(inp)` | 행에 `preliminary`(재판정, 없으면 독립 판정기 라벨), `preliminary_source`(`adjudicated`/`labeller`), `label_source`(`human` > `adjudicated` > `labeller`) 추가. 사람 라벨이 있으면 `label` = 사람 라벨 |
| `precision_counts(rows)` | 분모(검증기가 `arbitrage_validated` 로 낸 행)에서 라벨이 `unclear` 인 행을 뺀다. `subset_metrics`·모듈 설명·EVALUATION.md 의 정의('`unclear` 는 지표에서 뺀다')와 맞춘 것이다. 예비 라벨에는 검증 + `unclear` 행이 0건이라 사람 라벨이 없을 때 출력은 그대로다 |
| `kappa(pairs)` | Cohen's kappa. 쌍이 없거나 우연 일치가 1이면 `None` |
| `human_review_block(rows, human)` | 아래 4.2 |
| `evaluate(inp)` | 사람 라벨이 있을 때만 `labels_source`·`notes` 문구를 바꾸고, `hard_errors[]` 에 `label_source`, 최상위에 `human_review` 를 더한다 |
| `evaluate_all(..., human_labels=None)` | v2·v1 블록 모두 사람 라벨을 쓴다. `blind_v2` 는 다른 라벨러 실행이라 바꾸지 않는다 |

`--human-labels` 를 주지 않으면 출력이 바이트 단위로 같다(`test_evaluate_answer_set.py::test_with_real_data_human_labels_come_first` 가 확인).

## 3. 파라미터 표

| 이름 | 값 | 단위 | 위치 | 근거 |
| --- | --- | --- | --- | --- |
| 검토 건수 | 30 | 건 | `review_items.py:37` | 검토자 한 명이 하루 안에 볼 수 있는 양(건당 5~10분). 탐색값, 근거 없음 |
| 시드 | 20261114 (순서는 +1) | | `review_items.py:36` | 작성 날짜 |
| 층 | 아비트라지 / not_arbitrage / 기타(lp_redemption·liquidation·unclear) | | `review_items.py:39` | 과제 요구(예비 라벨 기준 비율 유지) |
| 토큰 정보 블록 | 53,182,362 | 블록 | `review_items.py:38` | 검증기 고정 종료 블록 = 정답셋 W1 끝. 움직이는 태그는 캐시할 수 없다 |
| 요청 간격 | 0.25 | 초 | `review_items.py:42` | 초당 5요청 이하(다른 갈래와 키를 나눠 씀) |
| 메모·이름 길이 | 500, 40 | 자 | `review_labels.py:24`, `76-review.js:18` | 탐색값, 근거 없음 |
| 요청 본문 상한 | 4096 | 바이트 | `server.py:359` | 라벨 1건(메모 500자 한글 1500바이트) 여유. 탐색값 |
| 하루 저장 한도 | 300 (`REVIEW_LIMIT`) | 건/UTC 하루 | `server.py:358` | 30건 × 검토자 여러 명 + 여유. 탐색값 |
| 라벨 기준 판 | `label-guide-v1`, SHA-256 `e97e8d2f…02fb` | | `review_labels.py:17-18` | `docs/LABEL_GUIDE.md` 현재 판 |

## 4. 데이터 형식

### 4.1 `mockup-data/review_items.json` (`review_items.py` 출력, 화면 `#/review` 입력)

시각을 싣지 않아 같은 입력이면 다시 돌려도 바이트가 같다. 정답셋 거래 해시와 그 거래의 주소는 전체를 싣고, 비공개 주소(`private_addresses`)는 `0x1234…abcd` 로 가린다.

| 키 | 담은 내용 |
| --- | --- |
| `version`, `seed`, `n`, `guide_version`, `columns`, `labels` | 버전, 시드, 건수(30), 라벨 기준 판, CSV 열, 라벨 값 |
| `sampling` | `rule`, `strata{arbitrage, not_arbitrage, other}{pool, picked}`, `adjudicated`(재판정 58건에 든 수), `by_stratum`(S1·S2 수) |
| `tokens` | `{토큰: {symbol, decimals}}` (모르면 `null`) |
| `items[]` | `n`(R01~), `id`(AS###), `tx`, `block`, `tx_index`, `time`(UTC), `status`(1/0), `sender`, `to`, `value_wei`, `method`(선택자 10자), `gas{l2_wei, l1_wei, total_wei}`, `transfers[]{i, token, sender, recipient, raw}`, `swaps[]{i, kind, market, token_in, raw_in, token_out, raw_out}`(로그 순서), `undecoded_swaps[]{i, kind}`, `events{liquidation, flash, liquidity, lending, unidentified, non_erc20_transfer, logs}`, `sender_net[]{token, raw}`(보낸 EOA + 호출 컨트랙트의 Transfer 순변화), `reveal{verifier, preliminary, preliminary_source}`(저장한 뒤에만 그린다) |
| `source` | `inputs`(입력 SHA-256), `to_block`, `masked_private`(30건에 나온 비공개 주소 수) |

### 4.2 `answer_set_eval.json` 의 `human_review` (`--human-labels` 를 줄 때만)

| 키 | 담은 내용 |
| --- | --- |
| `labels_source` | 사람 라벨 출처 설명. 검토자 이름은 싣지 않는다 |
| `records`, `rejected_rows`, `rejected_reasons` | 읽은 올바른 기록 수, 버린 행 수와 이유별 수 |
| `transactions`, `used`, `used_by_set`, `not_in_key` | 사람 라벨이 있는 거래 수(충돌 포함), 평가에 쓴 수와 집합별 수, 정답셋 키에 없는 거래 수 |
| `conflicts` | 검토자끼리 라벨이 다른 거래 `{tx(가림), labels}`. 이 거래는 예비 라벨을 그대로 쓴다 |
| `label_source` | 집합별 라벨 출처 등급 건수 `{human, adjudicated, labeller}` |
| `agreement` | 사람 라벨 vs 예비 라벨: `exact`(5개 라벨 일치 `{k,n,value,ci}`), `exact_kappa`, `class`(아비트라지/아님/판단 불가), `class_kappa`, `by_preliminary_source{adjudicated, labeller}` |
| `disagreements` | 다른 거래 `{id, set, tx(가림), human, preliminary, preliminary_source, verifier}` |
| `human_only` | 정답셋에서 사람 라벨이 있는 거래만으로 본 `subset_metrics`(정밀도·재현율 `{k,n,value,ci}`, Wilson 95%) |
| `note` | 읽는 법 한 줄 |

사람 라벨이 있으면 최상위 `labels_source` 는 "사람 검토 라벨 N건(최우선) + 원문 재판정 + 독립 판정 에이전트 라벨…", `generated_from` 에 `human_labels` 의 SHA-256 이 더해진다.

## 5. 사용법

### 5.1 운영자 (서버)

1. 운영 폴더의 `.env`(또는 `RADIUS_ENV_FILE` 이 가리키는 파일)에 `REVIEW_TOKEN=<긴 무작위 문자열>` 한 줄을 넣는다. 값은 직접 만들고 검토자에게만 따로 전한다. 넣지 않으면 저장 API 는 503 이고 화면은 CSV 경로만 쓴다.
2. 서버를 다시 시작한다(`launchctl kickstart -k gui/$(id -u)/com.radius-poc.web` 또는 `deploy/server-install.sh`). 토큰은 요청마다 다시 읽으므로 `.env` 만 바꿔도 반영된다.
3. 검토가 끝나면 `curl -H "X-Review-Token: $REVIEW_TOKEN" https://<사이트>/api/review/export -o review_labels.csv` 로 받는다(또는 운영 PC 의 `site-server/state/reviews/*.jsonl`).

### 5.2 검토자 (화면)

1. 사이트에서 `#/review` 를 연다. 이름을 적고, 받은 토큰을 넣는다(창을 닫으면 지워진다).
2. 거래를 하나 열고 위에서부터 거래 요약 → 스왑 순서 → 토큰 이동 → 이벤트·보낸 쪽 순변화를 읽는다. 필요하면 'Basescan 에서 열기'.
3. 기준 문서 순서대로 라벨 하나, 청산·플래시론 표시, 메모(판단 불가면 이유 필수)를 남긴다.
4. '서버에 저장'. 서버가 꺼져 있거나 토큰이 없으면 'CSV 용으로 확정'을 누르고, 끝난 뒤 목록에서 'CSV 내려받기'로 받은 파일을 전달한다.
5. 저장하면 그 거래의 비교(내 라벨 · 예비 라벨 · 검증기 판단)가 보이고, 라벨은 화면에서 고칠 수 없다. 고칠 일이 있으면 메모로 알린다(서버 API 는 같은 거래의 새 기록을 받고, 평가는 검토자별 가장 늦은 기록을 쓴다).

### 5.3 평가에 반영 (오프라인)

```bash
# 검토 대상·화면 자료 다시 만들기 (캐시만, 네트워크·키 없이)
# 저장소 루트에서 실행. radius-data/ 는 저장소 루트 아래(USER_MANUAL 3.1)
python3 data-pipeline/review_items.py --data radius-data --out radius-data/review --offline
# 사람 라벨을 넣어 평가 (사람 라벨이 없으면 --human-labels 를 빼면 지금 결과와 바이트가 같다)
python3 data-pipeline/evaluate_answer_set.py --data radius-data --human-labels review_labels.csv
bash deploy/build.sh
```

## 6. 한계

- 블라인드는 화면 표시 기준이다(사이드바에도 '화면 블라인드'로 적는다). 비교용 값(`reveal`)이 페이지 자료에 들어 있어, 페이지 원문을 열면 미리 볼 수 있다. 서버에서 저장 뒤에만 내려주는 방식은 서버가 꺼진 경우(CSV 경로)를 지원할 수 없어 쓰지 않았다.
- 토큰 하나를 검토자 모두가 쓴다. 검토자 이름은 본인이 적는 값이고 서버가 확인하지 않는다.
- 화면의 '보낸 쪽 순변화'는 Transfer 로그만 더한 값이다. 네이티브 ETH(내부 전송), 가스비 환산 가격, 그 거래에서만 쓰인 다른 실행 주소는 없다(무료 플랜에서 trace 불가). 이 부분은 Basescan 으로 확인해야 한다.
- 30건은 정답셋 184건의 표본이다. 사람 라벨만의 정밀도·재현율은 구간이 넓다(예: 8건 중 8건이어도 95% 하한 약 0.68).
