# 사용자 설명서

이 문서는 Radius 담당자가 결과 화면을 읽고, 같은 결과를 직접 다시 만들어 보고, 정답 라벨을 작성하는 방법을 설명합니다.
기준 커밋은 `b68e20d` 입니다. 함수·파라미터·데이터 형식의 세부는 [SPEC.md](SPEC.md) 에 있습니다.

주소와 거래 해시는 `0x1234…abcd` 처럼 앞뒤만 적습니다. 전체 값과 원문은 저장소 밖 `radius-data/` 에만 있습니다.

## 1. 먼저 알아 둘 용어

| 용어 | 뜻 |
| --- | --- |
| EOA | 개인 키로 거래를 보내는 일반 주소입니다 |
| 아비트라지 | 같은 자산을 서로 다른 시장에서 사고팔아 시장 사이 가격 차이로 수익을 내는 거래입니다 |
| 주소 선별 | 주소의 전송 이력만 보고 자동화 정도를 점수(0~3점)로 매겨 단계를 붙이는 1단계입니다. 아비트라지를 확정하지 않습니다 |
| 직접 근거 검증기 | 거래 1건의 영수증 원문으로 아비트라지 필수 근거 7개를 확인하는 2단계입니다 |
| 필수 근거 7개 | 성공한 실행, 서로 다른 시장, 같은 자산·수량, 전체 자금 흐름, 순수익, 가격차 수익원, 대안 설명입니다. 주소 선별과 직접 근거 검증기가 쓰는 항목이며 판정 기준 v2 와는 다릅니다 |
| 판정 기준 v2 | 매수·매도 짝의 손익을 가격차·시간·실행 성분으로 나눠 아비트라지 후보인지 보는 규칙입니다 |
| 수치 조건 | 판정 기준 v2 의 수치 검사 6개입니다. 판정 조건 4개(가격차 비중, 대응 매수·매도 간격, 순포지션 변화, 비용 조건)와 연결 범위 조건 2개(연결 시간창, 수량 허용 오차)로 이루어집니다 |
| PoC 규칙 엔진 | `mockup-data/rules.js` 입니다. 전송 이력에 규칙 6개를 적용하는 시범 엔진이며 정답 기준이 아닙니다 |
| 판단 보류 (hold) | 판정 기준 v2 나 직접 근거 검증기에서 근거가 다 확인되지 않아 결론을 내지 않은 상태입니다 |
| 판정 보류 (pending_data) | 주소 선별에서 매도 관측이 부족해 단계를 정하지 않은 상태입니다. hold 와 다른 상태입니다 |
| 원문 캐시 | 블록체인 노드(RPC) 응답을 바이트 그대로 저장한 파일입니다. 오프라인 재실행은 이 파일만 읽습니다 |
| 기업 담당자가 알려 준 EOA 5개 | Radius 담당자가 아비트라지 예시로 알려 준 주소 5개입니다 (`radius-data/known_arb5`) |

## 2. 화면 사용법

### 2.1 여는 방법

```bash
bash deploy/build.sh                       # site/index.html, site/story.html 생성
PORT=8792 python3 site-server/server.py    # http://127.0.0.1:8792
```

`site/index.html` 을 브라우저로 바로 열어도 저장된 결과 화면은 모두 보입니다. 서버는 처음 보는 주소의 실시간 판정(2.4-1절)과 LLM 실시간 분석에만 필요합니다. 실시간 판정은 Alchemy 키가 있어야 합니다(`ALCHEMY_API_KEY` 환경 변수, `RADIUS_ENV_FILE` 이 가리키는 파일, 저장소 루트 `.env` 순서로 찾습니다).
`PORT` 를 주지 않으면 서버는 8791 번 포트를 씁니다.

### 2.2 검색

화면 위 검색창에 주소(42자)나 거래 해시(66자)를 넣으면 다음 순서로 이동합니다.

1. 미리 저장한 주소 프로필이면 `#/a/<id>` 로 갑니다.
2. 판정 기준 v2 사례의 거래 해시면 `#/criteria/<번호>` 로 갑니다.
3. 주소 선별 300개 안의 주소면 `#/screen/<주소>` 로 갑니다.
4. 300개 밖의 주소(42자)는 `#/screen/<주소>` 로 가서 실시간 판정 화면을 엽니다(2.4-1절).
5. 거래 해시(66자)는 `#/live/<값>` 으로 가서 실시간 분석을 시작합니다. 300개 밖 주소의 실시간 판정 화면에서도 "LLM 분석(기준선) 보기" 로 같은 분석을 열 수 있습니다. 서버가 공개 API 로 최근 기록을 모으고 규칙 엔진을 돌린 뒤 LLM 으로 판정합니다(40~80초). LLM 호출은 서버 전체에서 100회로 제한되며(`LLM_LIMIT`), 같은 값은 저장된 결과를 다시 보여 줍니다.

### 2.3 `#/screen` 주소 검사 결과

무작위로 고른 활동 주소 300개의 주소 선별 결과입니다. 저장된 결과를 보여 줄 뿐 새로 분석하지 않습니다.

화면의 숫자:

| 표시 | 뜻 |
| --- | --- |
| 단계별 주소 수 | 현재 화면 자료(v6) 기준 자동화 의심 132, 근거 부족 107, 판정 보류 61 입니다 |
| 아비트라지 단계 0개 | 이 화면 자료는 직접 근거 검증기 결과 없이 만들어서 아비트라지 단계가 구조상 0개입니다. 아비트라지 주소가 없다는 뜻이 아닙니다 |
| 점수 합계 (0~3) | 활동, 상대 집중, 매매 교대 세 항목의 합입니다. 각 항목 0~1점, 가중치 1, 기준점 2 입니다. 라벨로 보정하지 않은 초기값입니다 |
| 활동 | 하루 송신 100건 이상인 날이 2일 이상이거나 24시간 고르게 활동하면 1점, 그런 날이 1일이면 0.5점입니다 |
| 집중 | 송신 20건 이상 중 한 상대가 80% 이상이면 1점입니다. 그 상대가 ERC-4337 EntryPoint 공식 주소면 0점입니다 |
| 교대 | 매수·매도 추정 30건 이상, 적은 쪽 35% 이상, 방향 전환율 50% 이상이면 1점입니다. 매도 관측이 부족하면 0점입니다 |
| 전환율 경계 ±1%p | 전환율이 50% 에 가까워 다시 볼 만하다는 표시입니다. 판정을 바꾸지 않습니다 |
| 대표 10건 | 이전 문서에서 고른 10개 주소입니다. 무작위 표본이 아니며 정확도 계산에 쓰지 않습니다 |

`#/screen/f/<단계>` 는 단계별 목록(`automation_suspect`, `insufficient`, `pending_data` 등), `#/screen/f/rep` 는 대표 10건 목록입니다.

### 2.4 `#/screen/<주소>` 주소 상세

| 영역 | 읽는 법 |
| --- | --- |
| 판정 순서 | 단계를 위에서부터 차례로 검사해, 처음 해당하는 줄에 "여기서 결정" 표시가 붙습니다 |
| 점수 구성 | 항목별 점수와 그 근거가 된 수치(하루 최대 건수, 최다 상대 비중, 매매 수·전환율)를 보여 줍니다. 항목을 펼치면 근거 거래 예시가 나옵니다 |
| 관측 범위와 수집 잘림 | 이 주소에서 실제로 본 기간입니다. "잘림"은 수집 상한에 걸려 더 오래된 기록을 받지 못했다는 뜻이고, 이 범위 밖 거래는 보지 않았습니다 |
| 판정 보류인 이유 | 매도 후보의 ETH 수령을 몇 건 확인하지 못했는지 보여 줍니다 |
| 필수 근거 항목 | 아비트라지 필수 근거 7개입니다. 주소 선별 단계에서는 대부분 "검증 대기"이며, 이것은 아직 확인하지 않았다는 뜻입니다 |
| 근거 거래 | 블록, 시각(UTC), 토큰 수량, 원문 위치(`/out/N` 은 파일 안 위치, 로그 #은 체인의 로그 번호)와 BaseScan 링크입니다 |
| 대표 10건 비교 | 이전 문서 단계와 이번 단계를 나란히 보여 줍니다. 수집 시점이 달라 변화 전부를 기준 수정 효과로 볼 수 없습니다 |

### 2.4-1 `#/screen/<주소>` 실시간 판정 (300개 밖의 주소)

300개에 없는 EOA 주소를 넣으면 저장된 300개와 같은 코드로 지금 판정합니다. 순서는 수집 → 점수 계산(v6) → 직접 근거 검증기 → 단계 결정이며, 결과는 2.4절과 같은 화면("거래 근거"의 필수 근거 7개 포함)으로 그립니다.

1. "실시간 판정 시작" 을 누릅니다. 버튼 옆에 오늘 남은 횟수가 나옵니다.
2. 진행 줄에 지금 하는 일이 나옵니다: 기준 블록 확인 → 주소 확인 (EOA 여부) → 거래 목록 수집 중 (송신 N쪽 · 수신 M쪽) → 점수 계산 → 검증기 거래 목록 수집 → 검증기 실행 (k/50) → 결과 정리. 다른 판정이 돌고 있으면 "대기 중 (앞에 N건)" 이 나옵니다. 서버는 한 번에 한 주소만 판정합니다.
3. 끝나면 결과 위에 "실시간으로 계산한 결과 · 기준 블록 N · 계산 시각" 이 붙습니다. 단계의 뜻은 저장된 300개와 같습니다. 판정 코드 파일의 SHA-256 이 300개를 만든 코드와 다르면 "주의 · 300개 결과를 만든 뒤 판정 코드가 바뀌었습니다" 가 함께 나옵니다.

| 항목 | 값 |
| --- | --- |
| 기준 블록 | 시작할 때의 Base `safe` 블록입니다. 그 블록까지의 기록만 봅니다. 300개는 다른(더 이른) 블록 기준이라 같은 주소라도 결과가 다를 수 있습니다 |
| 수집 범위 | 300개와 같습니다: 송신·수신 각 1쪽 1,000건, 추가 5쪽까지. 검증기는 최근 거래 최대 50건 |
| 걸리는 시간 | 2026-11-12 측정: 보통 주소 5~20초, 아비트라지 거래가 많은 주소 약 110초. 검증기가 아비트라지 후보 거래마다 잔액·로그를 확인하기 때문입니다. 화면 안내는 넉넉히 1~3분이라고 씁니다. 서버는 10분(`SCREEN_TIMEOUT`)이 지나면 멈춥니다 |
| Alchemy 요청 수 | 같은 날 측정: 보통 주소 27~83건(거래 영수증 50건이 대부분), 아비트라지가 많은 주소 639건(`eth_call` 308, `eth_getBalance` 156, `eth_getLogs` 113). 응답은 서버 캐시에 남아 같은 블록으로 다시 계산하면 0건입니다 |
| 하루 한도 | 새로 계산하는 주소 200회(UTC 하루, `SCREEN_LIMIT`). 실패하면 횟수를 돌려줍니다 |
| 같은 날 다시 | 같은 주소를 같은 UTC 날에 다시 열면 계산해 둔 결과를 바로 보여 주고 횟수를 쓰지 않습니다("오늘 계산해 둔 결과") |
| 컨트랙트 주소 | 판정하지 않고 "컨트랙트 주소입니다…" 를 보여 줍니다. EIP-7702 로 위임한 EOA 는 판정합니다 |
| 거래가 없는 주소 | 판정하지 않고 이유를 보여 줍니다 |
| 서버가 없을 때 | `site/index.html` 을 파일로 열었거나 서버가 응답하지 않으면 "실시간 판정 서버에 연결할 수 없습니다" 를 보여 줍니다 |

### 2.5 `#/criteria` 판정 기준 v2 사례

사례 7건에 같은 판정 기준 v2 를 적용한 결과입니다. 정답 라벨이 아니라 검토용입니다. `#/criteria/<번호>` 는 사례 상세, `#/criteria/vs/<a>/<b>` 는 두 사례 비교입니다.

| 표시 | 뜻 |
| --- | --- |
| ● / ✕ / ? / – | 통과 / 미충족 / 검증 대기 / 해당 없음 |
| 수익원 분해 | 총손익을 가격차 성분, 시간 성분, 실행 성분으로 나눈 값입니다. 세 값의 합은 가스비 전 총손익과 정확히 같습니다 |
| 가격차 비중 | 가격차 성분이 가격차·시간 성분 크기 합에서 차지하는 비율입니다. 70% 이상이어야 통과합니다 |
| 대응 매수·매도 간격 | 첫 거래부터 마지막 거래까지 걸린 시간입니다. 300초 이하여야 합니다 |
| 잔여 포지션 | 매수 합계와 매도 합계의 차이입니다. 큰 쪽의 3% 이하여야 합니다 |
| 연결 후보 비교 | 한 매도에 짝지을 수 있는 매수가 여럿일 때, 시간과 수량이 둘 다 더 가까운 후보만 고릅니다. 두 기준이 엇갈리거나 같으면 보류합니다. 선택은 같은 전략이라는 확정이 아닙니다 |
| 판단 보류 사유 | 수치 조건을 통과해도 근거 조건(같은 주체, 같은 자산, 자금 흐름 대사 등)이 남아 있으면 판단 보류입니다 |

현재 7건 모두 판단 보류입니다. POKT 사례는 수치 조건을 모두 통과했지만 근거 조건이 남아 있습니다.

### 2.6 `#/verify` 구현 검증

시스템 코드와 따로, 표준 라이브러리만으로 원본에서 다시 계산한 기대값과 시스템 출력을 나란히 대조합니다. `#/verify/<항목>` 은 해당 사례나 주소와 연결된 검사만 보여 줍니다.

| 표시 | 뜻 |
| --- | --- |
| 검사 | 전체 검사 수입니다 (현재 34) |
| 일치 / 불일치 | 기대값과 시스템 출력이 같은 / 다른 검사 수입니다 |
| 제외 | 대조하지 않은 검사 수와 그 이유입니다 (현재 3) |
| 주소 단위 일치 | 주소 묶음 검사에서 주소마다 따로 센 일치 수입니다. 묶음 검사는 한 주소라도 다르면 불일치입니다 |
| 저장된 기대값 재사용 | 원문(`radius-data`)이 없는 환경이라 다시 계산하지 않고 이전 기대값을 쓴 행입니다 |

모두 일치한다는 것은 문서화된 규칙대로 구현이 동작한다는 뜻입니다. 임계값이 맞는지, 입력 데이터가 완전한지, 실제 아비트라지인지(정답)는 이 화면이 말하지 않습니다.

### 2.7 `#/evidence` 거래 근거·정답셋 평가

직접 근거 검증기가 거래를 한 건씩 확인한 결과를 보여 주는 화면입니다. 위에서부터 7개 근거 설명, 검사 결과 표(알려진 5개·대조군·무작위 300개), 검증기를 켜고 단계가 바뀐 주소, 정답셋 평가, 한계 순서입니다.
주소 상세(`#/screen/<주소>`)의 '거래 근거' 구역에서도 이 화면으로 이어집니다.

**정답셋 평가 카드**는 검증기의 판단을 라벨과 대조한 결과입니다. 이 라벨은 사람이 붙인 것이 아니라 독립 판정 에이전트와 원문 재판정이 만든 **예비 라벨**이며, 카드 맨 위에 "예비 라벨, 사람 확인 전"이라고 표시합니다. 카드는 다음을 보여 줍니다.

| 항목 | 뜻 |
| --- | --- |
| 정밀도 | 검증기가 아비트라지라고 한 것 중 맞은 비율 (정답셋과 300개 주소 거래를 합침) |
| 재현율 | 실제 아비트라지 중 검증기가 확인한 비율. 보류는 놓친 것으로 셉니다 |
| 보류 비율 | 검증기가 판단을 미룬 거래의 비율 |
| 판정 정확도 | 검증기가 판단을 낸 것 중 맞은 비율 |
| 95% 구간 | 표본이 작아서 생기는 불확실한 폭입니다 |
| 혼동표 | 층(S1·S2)별로 예비 라벨과 검증기 판단(검증·보류·아님)의 건수 |
| 검증기가 놓친 이유 | 재판정한 거래 중 실제 아비트라지인데 보류된 거래의 막힌 지점(개선 목록) |
| 300개 주소에 주는 뜻 | 단계가 오른 9개 주소는 하한이고, 예비 라벨로는 11개 주소가 더 있습니다 |

숫자를 읽을 때는 `data-pipeline/reports/EVALUATION.md` 의 한계(20블록 구간 3개, 자동 라벨)를 함께 보십시오. 사람이 확인하기 전에는 확정 수치로 인용하지 않습니다.
평가 파일(`mockup-data/answer_set_eval.json`)이 없으면 카드는 '예비 라벨 작업 중'을 보여 주고 숫자를 말하지 않습니다. 파일을 만드는 방법은 `mockup-data/VERIFY.md` 2-2, 키 구성은 SPEC.md 4.6절에 있습니다.

### 2.8 단계 이름이 뜻하는 것과 뜻하지 않는 것

| 이름 | 뜻하는 것 | 뜻하지 않는 것 |
| --- | --- | --- |
| 자동화 의심 (주소 선별) | 보조 점수가 2점 이상입니다 | 아비트라지 봇이라는 뜻이 아닙니다 |
| 근거 부족 (주소 선별) | 점수가 2점 미만이고 다른 단계에 해당하지 않습니다 | 정상 주소나 사람이라는 뜻이 아닙니다 |
| 판정 보류 (pending_data, 주소 선별) | 매도 후보의 ETH 수령을 다 확인하지 못해 단계를 정하지 않았습니다 | 판정 기준 v2 의 판단 보류(hold)와 다른 상태입니다 |
| 아비트라지 에피소드 근거 (주소 선별) | 직접 근거 검증기가 이 주소의 거래 1건 이상에서 필수 근거 7개를 모두 확인했습니다 | 주소 전체가 아비트라지 봇이라는 뜻이 아닙니다 |
| 아비트라지 정황 강함 (주소 선별) | 서로 다른 검증 거래 2건 이상, 점수 2점 이상, 관측 부족 없음 | 운영 주체나 의도를 확정하지 않습니다 |
| 판단 보류 (hold) | 근거가 남아 결론을 내지 않았습니다 | 아비트라지라는 뜻이 아닙니다. 아니라는 뜻도 아닙니다 |
| 아비트라지 검증 (직접 근거 검증기) | 그 거래 1건에서 필수 근거 7개가 원문으로 모두 확인됐습니다 | 검증 0건이 아비트라지가 아니라는 뜻은 아닙니다. 대부분은 보류(hold)로 남습니다 |
| LP 회수 (lp_redemption) | 시작 토큰이 스왑이 아니라 유동성 회수를 거쳐 돌아온 거래입니다 | 아비트라지가 아닌 별도 유형입니다 |
| 청산 (liquidation) | 영수증에 청산 이벤트가 있습니다 | 다른 근거와 상관없이 먼저 정해집니다 |
| 아비트라지 후보 (판정 기준 v2) | 근거 조건과 수치 조건을 모두 통과했습니다 | 정답 라벨이 아닙니다 |
| 같은 컨트랙트를 호출함 | 분석에서 같은 틀로 묶었습니다 | 같은 운영자로 확인했다는 뜻이 아닙니다 |

## 3. 다시 돌리는 법

### 3.1 환경

| 항목 | 내용 |
| --- | --- |
| Python | 3.13.7 에서 확인했습니다. 파이프라인은 표준 라이브러리만 씁니다 |
| reportlab | 주소 선별 PDF 에만 필요합니다. 문서에는 `>=4.2,<5` 로 적혀 있으나 5.0.1 에서도 동작했습니다 |
| pytest | 8.4.2 에서 확인했습니다. 없으면 `python3 -m unittest discover -s data-pipeline` 으로 같은 테스트를 돌릴 수 있습니다 |
| Node.js | v26.6.0 에서 확인했습니다. 주소 선별이 규칙 엔진을 node 로 돌리고, 화면 테스트도 node 로 돌립니다 |
| 한글 글꼴 | PDF 기본 글꼴은 macOS 경로(`/System/Library/Fonts/Supplemental/AppleGothic.ttf`)입니다. 다른 OS 에서는 `--font` 로 지정합니다 |
| 원문 자료 | 저장소 루트 아래 `radius-data/` 에 있어야 합니다. 회사 자료라 Git 에 올리지 않습니다 |
| API 키 | 온라인 수집에만 필요합니다. 저장소 루트 `.env` 에 `ALCHEMY_API_KEY=<키>` 한 줄을 둡니다. 키를 화면이나 파일에 출력하지 않습니다 |

`direct_evidence.py` 와 `collect_answer_set.py` 는 `RADIUS_ENV_FILE=<.env 경로>` 로 다른 위치의 `.env` 를 쓸 수 있습니다. `screen_addresses.py` 와 `audit_screen_gains.py` 는 이 변수를 보지 않고 저장소 루트 `.env` 만 읽습니다.

### 3.2 무료 Alchemy 플랜의 제약

| 요청 | 결과 | 영향 |
| --- | --- | --- |
| `eth_getTransactionReceipt`, 과거 블록 `eth_call`, 과거 블록 `eth_getBalance`, `alchemy_getAssetTransfers` | 됩니다 | 모든 판정은 이 네 가지로 합니다 |
| `trace_transaction`, `debug_traceTransaction` | 막혀 있습니다 | 내부 호출과 내부 ETH 이동을 볼 수 없어, 로그와 블록 전후 잔고로 대신합니다 |
| `eth_getLogs` | 10블록 범위까지만 됩니다 | 정답셋 수집은 10블록씩 나눠 요청합니다 |
| Blockscout API v2 | 이 환경에서는 차단됐습니다 | 이름을 모르는 이벤트를 외부에서 해석하지 못합니다 |

요청이 너무 빠르면 429 오류가 납니다. 스크립트는 요청 사이에 `screen_addresses.py` 0.4초, `direct_evidence.py`·`collect_answer_set.py` 0.15초를 두고, 429 와 일시 오류는 최대 6회 다시 시도합니다.
무작위 300개 주소 검증(아래 표)은 약 40만 CU 로 추정했고, 무료 월 한도를 3,000만 CU 로 가정하면 약 1.3% 입니다. 이 한도는 가정이므로 실행 전에 Alchemy 대시보드에서 확인하십시오.

### 3.3 오프라인 재현 (네트워크·키 불필요)

저장된 원문만으로 다시 계산합니다. 아래 명령은 저장소 루트에서 실행하며, 출력 경로가 기존 결과와 같으므로 기존 파일을 덮어씁니다. 비교하려면 `--out` 을 다른 폴더로 주십시오.
시간은 작업에 쓴 Mac(arm64) 에서 잰 값입니다.

| 순서 | 명령 | 시간 | 확인한 결과 |
| --- | --- | --- | --- |
| 1 | `python3 data-pipeline/screen_addresses.py radius-data/random300/addresses.txt --out radius-data/random300/review-v3 --offline --workers 4 --public-summary radius-data/random300/review-v3/masked-summary.md` | 2분 42초 | 저장된 `results.json` 과 결과 동일, 가린 요약 동일 |
| 2 | `python3 data-pipeline/screen_addresses.py radius-data/random300/selected10.txt --out radius-data/random300/selected-v4 --offline --workers 4 --eth-back-limit 10000 --public-summary radius-data/random300/selected-v4/masked-summary.md` | 1초 미만 | 동일 |
| 3 | `python3 data-pipeline/audit_screen_gains.py --selected-dir radius-data/random300/selected-v4 --addresses radius-data/random300/selected10.txt --offline` | 측정 안 함 (짧음) | 파일 경로 외 동일 |
| 4 | `python3 data-pipeline/build_screen_report.py --all-results radius-data/random300/review-v3/results.json --selected-dir radius-data/random300/selected-v4 --reference radius-data/random300/source_detail.txt --out radius-data/random300/deliverables-v6` | 약 2초 | 단계 132 / 107 / 61, 경로 외 동일 |
| 5 | `python3 data-pipeline/validate_screen_review.py --report radius-data/random300/deliverables-v6/review_report.json --raw-dir radius-data/random300/selected-v4/raw --output radius-data/random300/deliverables-v6/검증결과.json` | 측정 안 함 (짧음) | 검사 1,341개 통과 |
| 6 | `python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_known_arb5.json --out radius-data/direct_evidence/known_arb5 --n 200 --offline` | 약 0.8초 | 600건: 검증 0, 청산 65, LP 회수 77, 보류 146, 아님 312. 가린 요약 동일 |
| 7 | `python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_controls.json --out radius-data/direct_evidence/controls --n 50 --offline` | 측정 안 함 (짧음) | 550건: 검증 2, 청산 0, LP 회수 0, 보류 327, 아님 221. 가린 요약 동일 |
| 8 | `python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_random300.json --out radius-data/direct_evidence/random300 --n 50 --offline` | 약 10초 | 13,251건: 검증 72, 청산 0, LP 회수 0, 보류 5,084, 아님 8,095. 가린 요약 동일 |
| 9 | `python3 data-pipeline/collect_answer_set.py --out radius-data/answer_set --offline` | 1초 미만 | `label_sheet.csv`, `tx_hashes.txt` 동일 |
| 10 | `python3 data-pipeline/direct_evidence.py --tx-list radius-data/answer_set/tx_hashes.txt --out radius-data/answer_set --cache radius-data/answer_set/raw --offline` | 1초 미만 | 184건: 검증 19, 청산 0, LP 회수 0, 보류 119, 아님 46 |
| 10-1 | 6~8번을 검증기 v2 결과로: `--out` 을 `radius-data/direct_evidence/known_arb5_v2`, `controls_v2`, `random300_v2` 로, 각각 `--cache radius-data/direct_evidence/cache` 를 붙임 | 측정 안 함 | 알려진 5개 600건: 검증 2, 청산 65, LP 회수 77, 보류 143, 아님 313. 대조군 550건: 검증 13, 보류 315, 아님 222. 무작위 300개 13,251건: 검증 521, 보류 4,633, 아님 8,097. 결과 동일 |
| 10-2 | 10번에 `--predictions-name predictions_v2.json` | 1초 미만 | 184건: 검증 46, 청산 0, LP 회수 0, 보류 89, 아님 49 |
| 10-3 | `python3 data-pipeline/evaluate_answer_set.py --data radius-data` | 1초 미만 | `mockup-data/answer_set_eval.json` 동일 (v1·v2 나란히, 2차 블라인드 포함) |
| 11 | `python3 data-pipeline/verify_pokt_link.py` 다음 `python3 data-pipeline/replay_pokt_candidates.py` | 짧음 | 네트워크 없이 동작 |
| 12 | `python3 data-pipeline/apply_criteria.py` | 짧음 | 저장된 `criteria_case_results.json`, `CRITERIA_CASE_RESULTS.md` 와 동일 |

오프라인 재실행에서 달라지는 값은 생성 시각(`generated_at`), 신규 요청 수, 파일 경로뿐입니다. 예외로, 9번의 `candidates.json` 은 `cache_requests_by_method` 도 달라질 수 있습니다. 같은 캐시 폴더에 10번의 검증기 요청이 나중에 더해졌기 때문입니다.

직접 근거 검증기 결과를 주소 선별 단계에 반영하려면 4번에 `--direct-evidence radius-data/direct_evidence/random300_v2/results.json` 을 붙이고 `--out` 을 다른 폴더(`deliverables-v8-direct`)로 줍니다(약 90초). 이 입력이 있어야 아비트라지 단계가 열립니다. 저장된 결과는 정황 강함 9, 에피소드 근거 16, 자동화 의심 123, 판정 보류 61, 근거 부족 91 입니다. 검증기 v1 결과(`random300/results.json`)로 만든 이전 묶음은 `deliverables-v7-direct`(정황 강함 4, 에피소드 근거 5, 자동화 의심 127, 판정 보류 61, 근거 부족 103)입니다.

다음 명령은 증거 DB(`data-pipeline/output/base-pilot/evidence.sqlite`)가 필요한데, 확인한 환경에 이 파일이 없어 돌려 보지 못했습니다: `prices.py --offline`, `pipeline.py collect --offline`, `analyze_cases.py --offline`, `verify_atomic.py --offline`.

### 3.4 온라인 수집 (키 필요)

오프라인 명령에서 `--offline` 을 빼면 캐시에 없는 요청만 새로 보냅니다. 종료 블록이 고정돼 있어(직접 근거 검증기와 정답셋은 53,182,362) 같은 요청은 캐시를 다시 씁니다.

| 작업 | 명령 예 | 기록된 요청 수 | 요청 간격으로 계산한 최소 시간 |
| --- | --- | --- | --- |
| 기업 담당자가 알려 준 EOA 5개: 대상 계획 | `RADIUS_ENV_FILE=<.env 경로> python3 data-pipeline/direct_evidence.py --plan radius-data/known_arb5/addresses.txt --raw-dir radius-data/known_arb5/raw --group known_positive --targets radius-data/direct_evidence/targets_known_arb5.json --out radius-data/direct_evidence/known_arb5` | 위 판정과 합산 | |
| 기업 담당자가 알려 준 EOA 5개와 대조군: 판정 | 3.3절 6·7번에서 `--offline` 제외 | 처음 1,701건, 이후 잔고 대사 추가 424건, 합계 2,125건 | 약 5분 |
| 무작위 300개 주소 판정 | 3.3절 8번에서 `--offline` 제외 | 17,482건 | 약 44분 |
| 정답셋 선정과 예측 | 3.3절 9·10번에서 `--offline` 제외 | 플랜 확인 2 + 선정 603 + 예측 530 = 1,135건 (원문 약 41MB) | 약 3분 |
| 주소 선별 수집 | 3.3절 1·2번에서 `--offline` 제외 | 기록 없음 | 기록 없음 |

최소 시간은 요청 수에 요청 간격을 곱한 값입니다. 실제 시간은 응답 지연과 재시도 때문에 더 깁니다. 실행 시간을 기록한 자료는 없습니다.

`screen_addresses.py` 를 `--out`·`--public-summary` 없이 돌리면 `radius-data/random300/` 과 Git 이 추적하는 `data-pipeline/reports/random300_summary.md` 를 덮어씁니다. 원래 결과를 보존하려면 두 옵션을 꼭 주십시오.
주소 선별 온라인 수집은 `--out` 폴더의 `collection_manifest.json` 에 적힌 블록까지 받습니다. 이 파일이 없으면 그 시점의 최신 블록을 종료 블록으로 정해 기록합니다.
새로 수집하면 관측 구간이 달라지므로, 결과 차이를 코드 수정 효과로만 설명할 수 없습니다.

### 3.5 출력 위치

| 단계 | 위치 | Git |
| --- | --- | --- |
| 주소 선별 원문·결과 | `radius-data/random300/review-v3/`, `selected-v4/` | 제외 |
| 주소 선별 보고서 묶음 | `radius-data/random300/deliverables-v6/` (검증기 반영본 `deliverables-v8-direct/`, 이전 v1 반영본 `deliverables-v7-direct/`) | 제외 |
| 직접 근거 검증기 | `radius-data/direct_evidence/<실행>/results.json`, `masked-summary.md`, 공유 캐시 `radius-data/direct_evidence/cache/` | 제외 |
| 정답셋 | `radius-data/answer_set/` (`candidates.json`, `tx_hashes.txt`, `label_sheet.csv`, `predictions.json`, 캐시 `raw/`) | 제외 |
| 판정 기준 v2 | `data-pipeline/criteria_case_results.json`, `data-pipeline/CRITERIA_CASE_RESULTS.md` | 포함 |
| 화면 자료 | `mockup-data/screen_review.json`, `mockup-data/verify_expected.json` | 포함 |
| 사이트 | `site/index.html`, `site/story.html` | 제외 (빌드 결과) |

### 3.6 화면 자료 다시 만들기와 사이트 빌드

분석 코드를 고친 뒤에는 이 순서를 지켜야 합니다. 순서를 건너뛰면 예전 코드 기준의 "일치"가 화면에 남습니다. 자세한 설명은 `mockup-data/VERIFY.md` 에 있습니다.

```bash
# 1) 주소 선별: 3.3절 1~5번
# 2) 화면용 주소 검사 결과 (mockup-data/screen_review.json)
python3 mockup-data/export_screen_review.py   # 기본 입력 radius-data/random300/deliverables-v8-direct/review_report.json
# 2-1) 검증기 화면 자료와 정답셋 평가 (mockup-data/direct_evidence.json, answer_set_eval.json)
python3 mockup-data/export_direct_evidence.py
python3 data-pipeline/evaluate_answer_set.py --data radius-data
# 3) 판정 기준 v2 사례: 3.3절 11~12번
# 4) 기대값 (mockup-data/verify_expected.json). radius-data 가 있는 PC 에서 실행
python3 mockup-data/verify_expected.py
# 5) 빌드와 테스트
bash deploy/build.sh
cd data-pipeline && python3 -m pytest -q && cd ..
python3 -m unittest discover -s llm-baseline
node mockup-data/test_rules.js
node mockup-data/test_criteria_screen.js
node mockup-data/test_screen_review.js
node mockup-data/test_evidence.js
node mockup-data/test_verify.js
node mockup-data/test_live_screen.js
```

확인한 결과: `export_screen_review.py` 는 내보낸 시각만 다르고, `verify_expected.py` 는 생성 시각만 다르며 검사 34개 중 3개 제외입니다. `deploy/build.sh` 는 약 2초 걸립니다.
data-pipeline 테스트 232개 통과, llm-baseline 테스트 22개 통과, node 테스트 5개 모두 통과했습니다(2026-11-12, 검증기 v2).

`deploy/build.sh` 는 완전히 오프라인이 아닙니다. 주소 프로필의 논스를 공개 RPC 에 물어보며, 실패하면 그 값을 비워 두고 빌드를 계속합니다.

## 4. 라벨 작성법

정답 라벨은 검증기를 채점하는 기준입니다. 작성 기준은 [LABEL_GUIDE.md](LABEL_GUIDE.md) 에 있습니다. 요약하면 다음과 같습니다.

1. `radius-data/answer_set/label_sheet.csv` 를 엽니다. 행마다 거래 1건이며, 행 순서는 일부러 섞여 있습니다.
2. `basescan_url` 로 거래를 열고, 검증기 결과(`predictions.json`)는 보지 않습니다.
3. `label` 에 `arbitrage`, `not_arbitrage`, `liquidation`, `lp_redemption`, `unclear` 중 하나를 씁니다.
4. `liquidation`, `flash_loan` 칸에는 해당 이벤트가 있으면 1, 없으면 0 을 씁니다.
5. 확신이 없으면 `unclear` 로 두고 `note` 에 이유를 씁니다. 추측으로 `arbitrage` 를 붙이지 않습니다.
6. `labeler` 에 작성자 이름을 씁니다.

시트에는 층(S1/S2)과 검증기 출력이 없습니다. 라벨이 검증기와 독립이어야 채점이 의미가 있기 때문입니다.

## 5. 자주 생기는 문제

| 증상 | 원인과 대처 |
| --- | --- |
| `Alchemy 권한 오류로 멈춥니다 (…, HTTP 403)` (`screen_addresses.py`) | 무료 플랜에서 막힌 메서드이거나 키 권한 문제입니다. 재시도해도 풀리지 않습니다. `direct_evidence.py` 는 같은 상황에서 멈추지 않고 거부 응답(`http_403`)을 원문으로 저장합니다 |
| HTTP 429 가 반복되다 실패 | 요청이 너무 빠르거나 월 한도에 가깝습니다. `--workers` 를 줄이거나 시간을 두고 다시 실행합니다. `direct_evidence.py`·`collect_answer_set.py` 는 받은 응답을 캐시에 남겨 다시 요청하지 않지만, `screen_addresses.py` 의 온라인 실행은 주소 원문을 처음부터 다시 받습니다 |
| `eth_getLogs` 범위 오류 | 무료 플랜은 10블록 범위까지만 됩니다. 스크립트는 10블록씩 나눠 요청합니다 |
| `Offline cache miss: <메서드> …` | `--offline` 인데 필요한 응답이 캐시에 없습니다. `--cache` 경로가 맞는지 확인하고, 맞으면 키를 주고 온라인으로 한 번 돌립니다 |
| `Cached response checksum mismatch` | 캐시 파일이 바뀌었거나 깨졌습니다. 해당 파일을 지우고 온라인으로 다시 받습니다 |
| `TypeError: can only concatenate str …` (`screen_addresses.py`) | 키를 찾지 못했습니다. 저장소 루트 `.env` 에 `ALCHEMY_API_KEY` 가 있는지, 오프라인 재현이라면 `--offline` 을 빠뜨리지 않았는지 확인합니다 |
| 워크트리에서 키를 못 찾음 | `direct_evidence.py`·`collect_answer_set.py` 는 `RADIUS_ENV_FILE` 로 원래 체크아웃의 `.env` 를 지정합니다. `screen_addresses.py`·`audit_screen_gains.py` 는 이 변수를 보지 않으므로 워크트리 루트에 `.env` 가 있어야 합니다 |
| 워크트리에서 `radius-data` 를 못 찾음 | `radius-data/` 는 Git 밖이라 워크트리에 없습니다. 원래 체크아웃의 `radius-data` 를 워크트리 루트에 심볼릭 링크로 걸거나 경로를 직접 줍니다 |
| `--n must be 1..200` | 직접 근거 검증기의 대상당 거래 수는 1~200 만 됩니다 |
| PDF 생성 실패 | reportlab 이 없거나 한글 글꼴 경로가 없습니다. `pip install reportlab` 후 `--font` 로 글꼴을 지정합니다 |
| 테스트가 코드 해시 불일치로 실패 | 분석 코드를 고친 뒤 산출물(JSON)을 다시 만들지 않았습니다. 3.6절 순서대로 다시 만듭니다. 테스트를 고치거나 기대값을 시스템 출력에 맞춰 고치지 않습니다 |
| `#/verify` 에 불일치가 보임 | 기대값과 시스템 중 어느 쪽 규칙이 문서와 다른지 확인합니다. 원문이 없는 PC 에서 만든 기대값은 "저장된 기대값 재사용"으로 표시됩니다 |
| 실시간 판정: "서버에 Alchemy 키가 없습니다" | 서버 프로세스가 키를 못 찾습니다. `ALCHEMY_API_KEY` 또는 `RADIUS_ENV_FILE` 을 서버 환경에 주거나 저장소 루트 `.env` 를 만듭니다. 키는 로그와 화면에 나오지 않습니다 |
| 실시간 판정: "Alchemy 요청 한도를 넘었습니다" | 재시도(최대 5회, 1.5초부터 두 배씩 기다림) 뒤에도 429 가 이어졌습니다. 횟수는 돌려받았으니 잠시 뒤 다시 시도합니다 |
| 실시간 판정: "오늘(UTC) 새 주소 실시간 판정 N회를 모두 썼습니다" | 하루 한도(`SCREEN_LIMIT`)에 닿았습니다. UTC 자정에 풀립니다. 이미 계산한 주소는 계속 보입니다 |
| 실시간 판정: "컨트랙트 주소입니다" | EOA 만 판정합니다. 토큰·풀·라우터 주소는 대상이 아닙니다 |
| 화면에 "직접 근거 검증기 비활성이라 구조상 0" 이 보임 | 현재 화면 자료(v6)를 검증기 결과 없이 만들었기 때문입니다. 아비트라지 주소가 없다는 뜻이 아닙니다 |
