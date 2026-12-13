# 사용자 설명서

이 문서는 Radius 담당자가 결과 화면을 읽고, 같은 결과를 직접 다시 만들어 보고, 정답 라벨을 작성하는 방법을 설명합니다.
기준 커밋은 `b68e20d` 이고, 최종 확장 화면 6개(2.9~2.14절)와 그 재생성 방법(3.6~3.7절)은 통합 브랜치 `feat/final-web` 에서 더했습니다. 함수·파라미터·데이터 형식의 세부는 [SPEC.md](SPEC.md) 에 있습니다.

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
| 예비 라벨 | 검증기 코드를 보지 못한 별도 판정 에이전트의 라벨과, 갈린 58건의 원문 재판정을 합친 라벨입니다. 사람이 확인한 라벨이 아닙니다 |
| 청산 판정기 | 청산 이벤트가 있는 거래 1건을 상환·압류 다리와 직전 블록 오라클 가격으로 다시 열어, 청산 근거 7개를 확인하는 단계입니다 (`liquidation.py`) |
| 샌드위치 | 같은 블록·같은 풀에서 앞서 사고(앞) → 다른 사람의 같은 방향 거래(피해자) → 산 만큼 되파는(뒤) 거래 묶음입니다 |
| 백런 모양 | 어떤 거래 바로 다음 거래가 다른 주체에서 같은 풀을 반대 방향으로 거래한 것입니다. 순환이 있으면 백런 아비트라지로 셉니다 |
| 운영 주체 후보 | 거래·호출 결과로 직접 확인한 관계만으로 이은 주소 묶음입니다. 같은 운영자로 확인했다는 뜻이 아닙니다 |
| 이상 점수 | 주소별 행동 지표 12개가 무작위 300개 기준으로 얼마나 드문지 나타낸 값입니다. 위험이나 불법 판정이 아닙니다 |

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
| 단계별 주소 수 | 현재 화면 자료(검증기 v3 + 청산 판정을 켠 v10 보고서) 기준 자동화 의심 121, 근거 부족 85, 판정 보류 61, 아비트라지 에피소드 근거 24, 아비트라지 정황 강함 9 입니다 |
| 아비트라지 단계 33개 | 직접 근거 검증기 v3 가 검증한 거래가 있는 주소입니다. 검증 0건이 아비트라지가 아니라는 뜻은 아닙니다 |
| 청산 단계 0개 | 무작위 300개의 검사 거래에는 청산 이벤트가 0건이라 청산 단계 주소가 없습니다. 청산 판정은 `#/liquidation`(2.9절)에서 봅니다 |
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

**정답셋 평가 카드**는 검증기의 판단을 라벨과 대조한 결과입니다. 이 라벨은 사람이 붙인 것이 아니라 독립 판정 에이전트와 원문 재판정이 만든 **예비 라벨**이며, 카드 맨 위에 "예비 라벨, 사람 확인 전"이라고 표시합니다. 예비 라벨은 AI 가 붙였고 사람이 확인하지 않았습니다. 아래 숫자는 성능이 아니라 AI 라벨과의 일치입니다. 카드는 다음을 보여 줍니다.

| 항목 | 뜻 |
| --- | --- |
| 예비 라벨 일치(통과 중) | 검증기가 아비트라지라고 한 것 중 예비 라벨도 아비트라지인 비율 (정답셋과 300개 주소 거래를 합침) |
| 예비 라벨 아비트라지 중 찾은 비율 | 예비 라벨 아비트라지 중 검증기가 확인한 비율. 보류는 놓친 것으로 셉니다 |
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
| 청산 에피소드 근거 (주소 선별) | 청산 판정기가 이 주소의 거래 1건 이상에서 청산 근거 7개를 모두 확인했고, 아비트라지 단계는 아닙니다 | 청산 봇이라는 뜻이 아닙니다 |
| 청산 봇 정황 강함 (주소 선별) | 서로 다른 청산 검증 거래 2건 이상, 점수 2점 이상, 관측 부족 없음, 아비트라지 단계 아님 | 운영 주체나 의도를 확정하지 않습니다 |
| 판단 보류 (hold) | 근거가 남아 결론을 내지 않았습니다 | 아비트라지라는 뜻이 아닙니다. 아니라는 뜻도 아닙니다 |
| 아비트라지 검증 (직접 근거 검증기) | 그 거래 1건에서 필수 근거 7개가 원문으로 모두 확인됐습니다 | 검증 0건이 아비트라지가 아니라는 뜻은 아닙니다. 대부분은 보류(hold)로 남습니다 |
| LP 회수 (lp_redemption) | 시작 토큰이 스왑이 아니라 유동성 회수를 거쳐 돌아온 거래입니다 | 아비트라지가 아닌 별도 유형입니다 |
| 청산 (liquidation) | 영수증에 청산 이벤트가 있습니다 | 다른 근거와 상관없이 먼저 정해집니다 |
| 아비트라지 후보 (판정 기준 v2) | 근거 조건과 수치 조건을 모두 통과했습니다 | 정답 라벨이 아닙니다 |
| 같은 컨트랙트를 호출함 | 분석에서 같은 틀로 묶었습니다 | 같은 운영자로 확인했다는 뜻이 아닙니다 |

### 2.9 `#/liquidation` 청산 판정기

검증기가 `청산` 으로만 표시하고 더 보지 않던 거래를, 상환·압류 다리와 거래 직전 블록의 프로토콜 오라클 가격으로 다시 열어 "보너스로 수익을 낸 청산인지" 확인한 결과입니다. 저장된 결과를 보여 줄 뿐 새로 계산하지 않습니다.

| 구역 | 읽는 법 |
| --- | --- |
| 근거 7개 | 성공한 실행, 청산 이벤트(청산자가 이 거래의 주체), 상환·압류 복원, 전체 자금 흐름, 순수익(가스 뒤), 보너스 수익원(이익의 70% 이상이 청산 보너스), 대안 설명입니다 |
| 검사 결과 표 | 실행 4개(알려진 5개, 대조군, 무작위 300개, 정답셋)의 검사 거래 수, 청산 거래 수, 상태별 수입니다. 청산 거래는 알려진 5개의 65건뿐입니다 |
| 근거별 상태·EOA별 표 | 알려진 5개 청산 거래 65건의 근거별 충족 수와 송신 EOA 별 상태입니다. 주소는 0x 다음 4자·끝 4자만 보입니다 |
| 주소 단계 · 알려진 5개 EOA | 청산 판정을 넣었을 때 각 EOA 의 단계입니다. 아비트라지 단계가 먼저라 둘 다 받은 주소는 아비트라지 단계로 보입니다 |
| 예비 라벨과의 대조 | 라벨의 청산 표시와 영수증 청산 이벤트의 일치율입니다. 라벨이 모두 "청산 아님"이라 청산을 찾는 능력은 재지 못합니다 |
| 청산 거래 상세 | 펼치면 상환·압류·보너스·가스와 근거 7개가 보입니다. 비공개로 받은 주소의 거래라 블록·시각·거래 해시는 싣지 않고, 금액은 유효숫자 3자리로 줄였습니다 |

보너스 합계 0.0569 ETH 중 85%(0.0482 ETH)는 보류된 거래 한 건에서 나옵니다. 검증된 42건만 보면 보너스 0.00678 ETH, 가스 0.00329 ETH, 순수익 0.00307 ETH 입니다. 주소 상세의 '청산 근거' 구역은 그 주소에 청산 거래가 있을 때만 보이므로, 저장된 300개에서는 보이지 않고 실시간 판정으로 청산 봇 주소를 넣었을 때 보입니다.

### 2.10 `#/sandwich` 샌드위치 탐지

Base 와 이더리움에서 같은 블록·같은 풀의 샌드위치 후보를 판정기 `sandwich-v4` 가 모양과 순서로 가른 결과와, 백런 모양을 블록 영수증으로 센 결과입니다. 손익은 참고입니다.

- 위쪽 숫자 6개: Base 1시간 샌드위치 수(후보·아님·보류), 이더리움 1시간 샌드위치 수(이익·손해·손익 계산 못 함), 두 체인의 백런 모양 수, 사람 검토 수와 판정기와 같은 판단 수, 300개 주소의 아비트라지 검증 거래 중 샌드위치에 속한 수입니다. 샌드위치 수는 '샌드위치', '샌드위치 + 공격자 손해', '샌드위치 (손익 계산 못 함)'을 합친 수입니다.
- "왜 Base 에서는 0에 가까운가": Base 는 시퀀서 한 곳이 순서를 정하고 대기 중인 거래를 보여 주지 않아(비공개 멤풀) 앞에 끼어들기 어렵습니다. 이더리움은 번들로 순서를 정하고, 대가는 대개 뒤 거래의 높은 수수료로 내며, 일부는 블록 생산자에게 ETH 를 따로 보냅니다.
- "이더리움 사례 1건": 앞서 사기 → 피해자 거래 → 뒤따라 팔기 3건(단계마다 수수료 단가)과 손익입니다. 손익은 가스 뺀 값과, 공격자 묶음 밖으로 나간 ETH(블록 생산자 지급 추정)까지 뺀 값을 함께 봅니다. 거래 해시를 누르면 Etherscan 이 열립니다.
- "실행별 결과": 블록·스왑 거래·끼어들 기회·후보·샌드위치·보류·아님·예전 0.01% 기준 묶음·순서 섞은 대조 평균·백런·백런 아비트라지입니다.
- "이더리움 후보": 후보 전부와 판정, 손익(참고)입니다. 풀에 ETH 가 없던 건은 당시 가격으로 ETH 로 바꾼 값이 '(ETH 로 환산)'과 함께 보입니다.
- "사람 검토": 검토 화면 샌드위치 묶음 68건(이더리움 후보 53 + 뒤 거래만 있는 건 15)의 판정기 제안 × 사람 라벨 개수입니다. 검토 화면에 제안이 보였으므로 판정기를 다시 확인한 결과로 읽습니다. Base 는 블록 안 순서를 Basescan 으로 확인할 수 없어 사람 검토에서 뺐습니다.

샌드위치 수가 0 이어도 "절대 없다"가 아니라 "이 표본에서 0건"으로 읽습니다. 표본은 Base 1시간(1,826블록), 이더리움 1시간(300블록), 정답셋 60블록, 검증 거래 블록 509개뿐입니다.

### 2.11 `#/model` 규칙 vs 학습 모델

같은 거래·같은 예비 라벨로 직접 근거 검증기(규칙)와 학습 모델(GBDT, 로지스틱 회귀)을 나란히 비교합니다. 화면 위에 "예비 비교" 안내가 있습니다. 이 비교는 AI 가 붙인 예비 라벨로 학습하고 채점한 예비 비교이고, 중간보고서에는 검토 라벨이 확보되면 비교한다고 썼으므로 이 결과로 성능을 주장하지 않습니다. 숫자는 AI 라벨과의 일치입니다.

| 구역 | 읽는 법 |
| --- | --- |
| 무엇이 다른가 | 규칙은 거래마다 근거 로그를 보여 주고 근거가 모자라면 보류합니다. 모델은 영수증 숫자로 확률만 내고, 판단 이유는 특징 중요도(전체 평균)로만 보입니다. 보류는 "아비트라지 아님"으로 셉니다 |
| 위 숫자 4개 | 정답셋에서 규칙 v2 와 GBDT 의 예비 라벨 일치(통과 중)·예비 라벨 아비트라지 중 찾은 비율과 95% 구간입니다 |
| 한 줄 요약 | 정답셋 GBDT ↔ v2 의 판정 문구입니다. 예비 라벨 일치(통과 중) 판정이 시드에 따라 갈리면 "경계에 있다"고 덧붙입니다 |
| 부분집합 표 3개 | 정답셋 / 재판정 58건 밖 / 전체. 방법별 예비 라벨 일치(통과 중)·예비 라벨 아비트라지 중 찾은 비율·F1(두 값의 조화평균)과 구간, 짝 비교 판정("차이 없음" = 95% 구간 겹침), F1 차이(퍼센트포인트, %p)입니다 |
| 규칙이 보류한 거래에서 모델은 | 보류 거래 중 모델이 찾은 아비트라지와 잘못 잡은 수입니다 |
| 갈린 거래 | 원인 묶음을 펼치면 거래(가린 해시), 예비 라벨, 검증기 v2 상태, GBDT 확률, 맞은 쪽이 보입니다 |

라벨이 예비 라벨이라 모델 숫자는 "라벨러를 얼마나 흉내 내는가"로 읽습니다. 모델은 영수증 원문만 보고 규칙은 블록 상태(가격·잔고)도 읽으므로, 중간보고서 F-08 의 "같은 입력 특징" 비교와는 다릅니다.

### 2.12 `#/operators` 운영 주체 · 행동 패턴

여러 지갑을 쓰는 운영 주체 후보와 주소별 행동 지표를 보여 줍니다.

- "확인" 표시는 거래·호출 결과로 직접 확인한 관계, "추정" 표시는 묶음에 쓰지 않은 관계입니다.
- 이상 점수는 무작위 300개 기준으로 드문 정도입니다. 위험·불법·아비트라지 판정이 아닙니다.
- 주소 검사 결과(`#/screen/<주소>`) 아래쪽 '행동 패턴' 구역에서 그 주소의 이상 점수와 이유, 흐름 모양, 반복 경로, 속한 묶음을 봅니다.
- 공개 범위: 기업 제공 주소와 그 주소로만 알게 된 주소는 가려서 보이고, 가린 주소와 전체 주소가 함께 든 묶음은 목록에서 빠집니다(빠진 개수는 숫자 칸과 구역 제목에 나옵니다).

### 2.13 `#/calibration` 재현 검증 · 점수 보정

화면 숫자를 원본에서 다시 계산해 같은지 본 결과와, 자동화 점수 가중치를 출처가 다른 예비 라벨로 비교한 결과입니다.

| 구역 | 읽는 법 |
| --- | --- |
| 재현 검사 | 전체 검사 수와 통과 수입니다. 그중 "독립 재계산"은 원래 계산 함수를 쓰지 않고 따로 짠 계산이고, 나머지(보고서 검증기)는 원래 함수를 다시 돌린 것이라 공통 구현 오류는 잡지 못합니다 |
| 허점별 표 | 중간보고서 7.6 이 남긴 허점(빈 보고서, 수집 범위, 시점 섞임, 최종 표시 판정, 빈 이력, 해시 형식)마다 검사 수와 음성 테스트 이름입니다 |
| 점수 보정 | 라벨 출처별 양성·음성 수, 학습·보류 분할 지표, 결론입니다. 라벨이 22개(양성 20, 음성 2)뿐이라 현재 값(가중치 1·1·1, 기준 2점)을 유지했습니다 |

### 2.14 `#/review` 검토 · 라벨 남기기

사람이 무작위 300개 주소의 거래 118건(검증 통과 59, 해당 없음 29, 보류 모델 상위 15, 보류 무작위 15)을 직접 보고 라벨을 남기는 화면입니다. 거래마다 맨 위 카드 하나에 **프로그램의 제안**(직접 근거 검증기 v3 의 상태를 라벨 값으로 옮긴 말과 한 줄 요약: 해당 없음이면 이유(통과면 순이익이 그래프 상자에 있어 머리에는 없음). 거래가 실패한 것이면 '실패한 거래'가 머리에 표시됨. 보류(판단 불가)인 거래는 제안을 내지 않아 제목이 '제안 없음', 옆에 '프로그램이 판단하지 못한 거래입니다' 한 줄만 있고 이유·근거 칩은 없음. 근거 7개가 모두 충족이면 칩 하나, 아니면 충족 안 된 근거만 칩으로 보임. 이름은 칩에 마우스를 올리면 보임)과 **근거 그래프**(토큰이 네모, 스왑이 화살표, 순환으로 인정한 스왑은 주황색과 순증가·가스비·순이익 상자(시장·로그 번호는 화살표에 마우스를 올리면 보임), 나머지 스왑·해석하지 못한 스왑은 흐리게, 길면 줄바꿈. 순환은 아니어도 스왑이 한 줄로 이어져 같은 토큰으로 돌아오면 '번 것'(줄었으면 '잃은 것'), 보낸 쪽이 보탠 토큰('더 넣은 것', 남았으면 '남은 것', 있을 때만 한 줄씩), 가스비를 회색 상자로 보이고, 맨 아래에 이 거래의 스왑 비율로 출발 토큰 한 단위로 합친 '합치면 약 … · 손해(이득)' 한 줄을 보임(환산할 가격이 없으면 '합칠 수 없음'). 주황 상자는 '번 것'·가스비·가스 뺀 순이익. 스왑이 없는 거래는 주소가 둥근 회색 칸, 토큰 이동이 화살표인 그래프)를 보여 주고, 그 아래 '그 밖의 기록'에 토큰 이동·스왑이 아닌 로그를 한 줄씩 풀어 적습니다(머리에 `그 밖의 기록 N줄` 과 종류별 개수 칩이 늘 보입니다. 풀지 못한 것은 빨간 `풀지 못함`, 토큰 이동 기록에 없는 잔고 이동은 주황 `장부 밖 이동`으로 한 줄씩 펼쳐 보이고, 같은 금액의 토큰 이동이 있는 `금액 일치`·유동성·대출·무관한 기록은 `나머지 N줄 보기` 안에 접혀 있습니다. 스왑이 없는 거래는 장부 밖 이동도 그래프에 점선 화살표로 나옵니다). 기존 표본에 더해, 새 검증 결과에서 새로 통과한 거래 33건 중 무작위 4건(1건은 이미 목록에 있어 새로 더해진 것은 3건)도 검토합니다. 제안이 판단 불가이면서 풀지 못한 기록이 남은 거래는 검토 목록에서 빼고(목록에 `제외 N건` 한 줄만 표시), 나머지 거래에 R01부터 번호를 붙입니다. 바로 아래에 라벨 입력이 있습니다. 거래 해시·블록·시각·보낸 EOA·호출 컨트랙트·가스비와 스왑 순서·토큰 이동·이벤트는 폼 아래 '자세히 보기' 하나에 접혀 있습니다. 라벨은 미리 골라 두지 않습니다. 그래서 이 라벨은 독립(블라인드) 판정이 아니라 제안을 보고 사람이 확인한 것입니다(`label-guide-v2`). 묶음·모델 점수는 화면에도 페이지 자료에도 없고, 어느 거래가 어느 묶음인지는 레포 밖 `radius-data/review/review_key.json` 에만 있습니다.

1. `#/review` 를 열고 이름을 적고, 운영자에게 받은 토큰을 넣습니다(창을 닫으면 지워집니다).
2. 거래를 하나 열고 프로그램의 제안과 근거 그래프를 본 뒤, 필요하면 아래 접힌 스왑 순서·토큰 이동·이벤트·보낸 쪽 순변화를 펼치고 'Basescan 에서 열기'로 그 제안이 맞는지 확인합니다.
3. 라벨 하나(아비트라지 / 아비트라지 아님 / 판단 불가, 청산·유동성 회수는 '다른 라벨')와 검토자 이름을 정합니다. 메모는 판단 불가를 고르면 나타나고(이유 필수), 다른 라벨은 '메모 추가'로 엽니다. 청산·플래시론 표시는 화면이 거래의 이벤트에서 자동으로 채웁니다. 제안과 다르게 보이면 다르게 붙입니다. 기준은 [LABEL_GUIDE.md](LABEL_GUIDE.md) 입니다.
4. '저장'을 누르면 저장이 끝난 뒤 다음 미작성 건으로 넘어갑니다. 저장 단추는 하나뿐입니다. 서버가 꺼져 있거나 토큰이 없으면 누르면 저장하지 않고 '지금은 저장할 수 없습니다'만 보입니다. 입력 중인 값은 브라우저에 남아 화면을 다시 그려도 사라지지 않습니다.
5. 목록은 프로그램의 제안이 아비트라지인 건('먼저 볼 것', 지금 62건)을 앞에(R01부터), 나머지('선택, 시간이 남으면', 지금 56건)를 뒤에(R118 까지) 둡니다. 번호는 화면에서 보는 순서대로 붙습니다. 저장하면 같은 순서의 다음 미작성 건으로 넘어가고, 저장한 건을 다시 열면 내 라벨과 저장 시각이 보이며 라벨은 화면에서 고칠 수 없습니다. 고칠 일이 있으면 메모로 알립니다. 목록 위의 'n/118 저장'이 진행 상황입니다.

목록과 상세의 상태는 서버 기록 기준입니다. 다른 기기·브라우저에서 저장한 건도 `저장됨 · 저장한 사람 이름` 으로 보이고, 진행 수와 '다음 미작성 건'도 그 기준입니다. 다른 사람이 저장한 건을 열면 입력 폼 대신 '저장한 라벨 (이름)' 이 보입니다. 서버 기록을 받지 못하면 이 브라우저에 남은 기록만으로 보입니다.
AI에게 물어보기 (서버가 켜 둔 경우에만 보임): 라벨 입력 아래 접힌 'AI에게 물어보기'를 펼치고 질문을 적어 '보내기'를 누릅니다. 암호는 없습니다.
AI 는 서버가 가진 그 거래의 자료(스왑 순서·토큰 이동·순변화·가스비·프로그램의 상태와 이유)만 보고 답하며, 자료에 없는 것은 추정이라고 밝힙니다. 틀릴 수 있으니 참고만 하고 라벨은 직접 정합니다.
대화는 저장되지 않고 다른 거래로 넘어가면 지워집니다. 사이트 주소를 아는 누구나 쓸 수 있고 운영자의 구독 사용량을 쓰므로, 하루 전체 500회, 접속 주소당 1분에 5회, 동시에 2개까지로 제한합니다.
운영자는 `.env`(또는 환경 변수)에 `REVIEW_CHAT=1` 을 넣고 서버를 다시 시작합니다. 운영 PC 에서 `claude` CLI 가 claude.ai 계정으로 로그인돼 있어야 하고, 둘 중 하나라도 없으면 이 블록은 보이지 않습니다. 끄려면 `REVIEW_CHAT` 을 지우고 서버를 다시 시작합니다.

샌드위치 묶음 (`#/review/sandwich`): 목록 위의 탭 `아비트라지 116건 | 샌드위치 68건` 으로 옮깁니다. 이더리움만 68건이고 S01~S68 번호가 블록 순으로 붙습니다. 아비트라지 116건의 번호·목록·저장 기록은 그대로입니다.

- 판정기 `sandwich-v4` 가 이더리움 1시간에서 찾은 후보 53건과, 같은 시간의 '뒤 거래만 있는 거래' 15건(피해자 바로 다음에 다른 쪽이 반대 방향으로 거래했지만 앞 거래가 없는 건)이 블록 순으로 섞여 있습니다. 15건은 판정기가 "아님"이라고 본 것도 사람이 원문으로 확인하려고 넣었습니다.
- Base 후보는 뺐습니다. Base 에서는 공격자가 피해자를 볼 수 있었는지가 추정한 Flashblock 조각에 달려 있는데, 그 조각은 Basescan 에 보이지 않아 사람이 원문으로 순서를 확인할 수 없습니다. Base 에 대한 결론은 판정기 결과와 그 한계로만 말합니다.
- 번호는 샌드위치 라벨이 하나도 저장되기 전에 다시 매겼습니다(예전 91건 때 번호와 다릅니다).

1. 건을 열면 맨 위에 **판정기의 제안**(샌드위치 / 샌드위치 + 공격자 손해 / 샌드위치 (손익 계산 못 함) / 샌드위치 아님 / 제안 없음)과 근거 칩이 있고, 그 아래 한 눈 요약(같은 풀과 토큰 쌍, 앞과 뒤 사이 거래 수, 앞에서 산 양과 되판 양 차이(참고, 0.01% 이하는 '정확히 되팖'), Base 는 추정 Flashblock 조각)과 **순서 그림**이 있습니다. 순서 그림은 블록 안 순서대로 앞 거래(공격자, 주황) → 피해자(회색, 같은 방향인지 표시) → 뒤 거래(공격자, 주황)를 한 줄씩 그리고, 줄 사이에 '바로 다음 거래' 또는 '사이 다른 거래 N건'을 적습니다. 피해자가 4건 이상이면 3건만 그리고 나머지는 한 줄로 묶습니다. 줄마다 '원문 ↗'이 이더리움은 Etherscan, Base 는 Basescan 으로 열립니다.
   '샌드위치 (손익 계산 못 함)'은 모양 근거가 모두 맞고 공격자 손익만 계산하지 못한 후보입니다. '제안 없음'은 모양 근거(예: Base 의 순서) 중 판단하지 못한 것이 있는 후보입니다(지금 이더리움 건에는 없습니다).
   뒤 거래만 있는 건은 제안이 '샌드위치 아님'(이유: 피해자 앞에 같은 공격자의 거래가 없음)이고, 순서 그림 맨 위에 '앞 거래 없음' 점선 상자, 그 아래 피해자 → 뒤 거래가 있습니다. 되판 양 차이와 손익 상자는 없습니다.
2. 공격자 손익(같은 토큰 순증가, 가스비, 가스 뺀 값)은 회색 점선 상자에 참고로만 보입니다. 풀에 ETH 가 없어 시작 토큰을 ETH 로 바꾼 후보는 가스 뺀 값이 ETH 로 나오고, '(ETH 로 환산)'에 마우스를 올리면 환산 근거가 보입니다. 근거 8개 표와 주소·순번 표는 접혀 있습니다.
3. 라벨은 샌드위치 / 샌드위치 아님 / 판단 불가 셋입니다. 모양과 순서만 봅니다. 공격자가 손해를 봤어도 모양이 맞으면 샌드위치입니다. 기준은 [LABEL_GUIDE_SANDWICH.md](LABEL_GUIDE_SANDWICH.md)(`sandwich-guide-v1`)입니다. 이름·토큰·저장·'저장됨 · 이름' 표시·고칠 수 없음·AI에게 물어보기는 아비트라지와 같습니다.

운영자(서버):

1. 운영 폴더의 `.env`(또는 `RADIUS_ENV_FILE` 이 가리키는 파일)에 `REVIEW_TOKEN=<긴 무작위 문자열>` 한 줄을 넣고, 값은 검토자에게만 따로 전합니다. 없으면 저장 API 는 503 이고 화면의 저장 단추는 '지금은 저장할 수 없습니다'만 보입니다.
   - 비밀번호 없이 저장하게 하려면 대신 `REVIEW_OPEN=1` 을 넣습니다(환경 변수도 됩니다). 화면의 토큰 칸이 사라지고, 누구나 저장·내보내기를 할 수 있으므로 공개 서버에서는 잠깐만 쓰고 끝나면 지웁니다. 하루 한도·입력 검증은 그대로입니다.
2. 서버를 다시 시작합니다(`launchctl kickstart -k gui/$(id -u)/com.radius-poc.web` 또는 `deploy/server-install.sh`). 토큰은 요청마다 다시 읽습니다.
3. 검토가 끝나면 `curl -H "X-Review-Token: $REVIEW_TOKEN" https://<사이트>/api/review/export -o review_labels.csv` 로 받습니다(또는 운영 PC 의 `site-server/state/reviews/*.jsonl`).

사람 라벨은 아직 0건입니다. 채점은 `python3 data-pipeline/review_eval.py --labels review_labels.csv --key radius-data/review/review_key.json --out radius-data/review/review_eval.json` 로 합니다(라벨이 0건이면 '검토 대기'). 결과에는 '제안을 본 검토라 독립 판정이 아니다'라는 주의가 붙고, 이전 판(`label-guide-v1`) 라벨은 섞어 세지 않습니다. 층별로 15~30건이라 구간이 넓습니다(예: 30건 중 30건이어도 95% 하한 약 0.89). 결과는 무작위 300개 주소의 거래에만 해당하고, 검토자는 [LABEL_GUIDE.md](LABEL_GUIDE.md) 기준을 쓰므로 '검증기가 그 기준을 맞게 적용했는가'만 확인됩니다.

## 3. 다시 돌리는 법

### 3.1 환경

| 항목 | 내용 |
| --- | --- |
| Python | 3.13.7 에서 확인했습니다. `model_compare.py` 만 아래 numpy·scikit-learn 을 쓰고, 나머지 파이프라인은 표준 라이브러리만 씁니다 |
| numpy, scikit-learn | `model_compare.py` 에만 필요합니다. numpy 2.4.0, scikit-learn 1.8.0 에서 확인했습니다. 없으면 `model_compare.py` 는 돌지 않고, 그 테스트 중 모델이 필요한 7개는 건너뜁니다 |
| lightgbm (선택) | 있으면 GBDT 기준 구현으로 쓰고, 없으면 sklearn `HistGradientBoostingClassifier` 를 씁니다(결과 파일 `gbdt_implementation` 에 실제 구현이 적힙니다). 4.7.0 에서 확인했습니다. 없으면 정답셋 예비 라벨 일치(통과 중) 판정이 'v2 가 높음'에서 '차이 없음'으로 바뀝니다(`MODEL_COMPARE.md` 6절) |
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
| 5 | `python3 data-pipeline/validate_screen_review.py --report radius-data/liquidation/deliverables-v10-direct-v3/review_report.json --raw-dir radius-data/random300/selected-v4/raw --direct-evidence radius-data/direct_evidence/random300_v3/results.json --liquidation radius-data/liquidation/random300/results.json --output <출력 경로>` | 측정 안 함 (짧음) | 검사 1,430개 통과 (2026-12-04, v10 보고서. v9 보고서와 v2 결과로도 2026-11-14 에 1,430개 통과). v6 보고서는 지금 코드로 검증하면 `code_sha256:screen_scoring.py` 등이 실패합니다(코드가 바뀐 뒤 만든 보고서가 아니라서, 의도한 동작) |
| 6 | `python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_known_arb5.json --out radius-data/direct_evidence/known_arb5 --n 200 --offline` | 약 0.8초 | 600건: 검증 0, 청산 65, LP 회수 77, 보류 146, 아님 312. 가린 요약 동일 |
| 7 | `python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_controls.json --out radius-data/direct_evidence/controls --n 50 --offline` | 측정 안 함 (짧음) | 550건: 검증 2, 청산 0, LP 회수 0, 보류 327, 아님 221. 가린 요약 동일 |
| 8 | `python3 data-pipeline/direct_evidence.py --targets radius-data/direct_evidence/targets_random300.json --out radius-data/direct_evidence/random300 --n 50 --offline` | 약 10초 | 13,251건: 검증 72, 청산 0, LP 회수 0, 보류 5,084, 아님 8,095. 가린 요약 동일 |
| 9 | `python3 data-pipeline/collect_answer_set.py --out radius-data/answer_set --offline` | 1초 미만 | `label_sheet.csv`, `tx_hashes.txt` 동일 |
| 10 | `python3 data-pipeline/direct_evidence.py --tx-list radius-data/answer_set/tx_hashes.txt --out radius-data/answer_set --cache radius-data/answer_set/raw --offline` | 1초 미만 | 184건: 검증 19, 청산 0, LP 회수 0, 보류 119, 아님 46 |
| 10-1 | 6~8번을 검증기 v2 결과로: `--out` 을 `radius-data/direct_evidence/known_arb5_v2`, `controls_v2`, `random300_v2` 로, 각각 `--cache radius-data/direct_evidence/cache` 를 붙임 | 측정 안 함 | 알려진 5개 600건: 검증 2, 청산 65, LP 회수 77, 보류 143, 아님 313. 대조군 550건: 검증 13, 보류 315, 아님 222. 무작위 300개 13,251건: 검증 521, 보류 4,633, 아님 8,097. 결과 동일 |
| 10-2 | 10번에 `--predictions-name predictions_v2.json` | 1초 미만 | 184건: 검증 46, 청산 0, LP 회수 0, 보류 89, 아님 49 |
| 10-3 | `python3 data-pipeline/evaluate_answer_set.py --data radius-data` | 1초 미만 | `mockup-data/answer_set_eval.json` 동일 (v1·v2 나란히, 2차 블라인드 포함) |
| 10-4 | 6~8번을 검증기 v3 결과로(화면이 쓰는 결과): `--out` 을 `radius-data/direct_evidence/known_arb5_v3`, `controls_v3`, `random300_v3` 로, 각각 `--cache radius-data/direct_evidence/cache` 를 붙임 | 무작위 300개 약 18초 | 새 요청 0. 알려진 5개 600건: 검증 2, 청산 65, LP 회수 77, 보류 141, 아님 315. 대조군 550건: 검증 13, 보류 142, 아님 395. 무작위 300개 13,251건: 검증 639, 보류 2,063, 아님 10,549 (2026-12-04) |
| 11 | `python3 data-pipeline/verify_pokt_link.py` 다음 `python3 data-pipeline/replay_pokt_candidates.py` | 짧음 | 네트워크 없이 동작 |
| 12 | `python3 data-pipeline/apply_criteria.py` | 짧음 | 저장된 `criteria_case_results.json`, `CRITERIA_CASE_RESULTS.md` 와 동일 |

오프라인 재실행에서 달라지는 값은 생성 시각(`generated_at`), 신규 요청 수, 파일 경로뿐입니다. 예외로, 9번의 `candidates.json` 은 `cache_requests_by_method` 도 달라질 수 있습니다. 같은 캐시 폴더에 10번의 검증기 요청이 나중에 더해졌기 때문입니다.

화면의 300개 결과는 4번에 `--direct-evidence radius-data/direct_evidence/random300_v3/results.json --liquidation radius-data/liquidation/random300/results.json` 을 붙이고 `--out radius-data/liquidation/deliverables-v10-direct-v3` 으로 만든 v10 보고서입니다(약 95초, 연구 폴더 루트에서 실행). 단계는 자동화 의심 121, 근거 부족 85, 판정 보류 61, 에피소드 근거 24, 정황 강함 9 입니다(2026-12-04). 검증기 v2 결과로 만든 이전 보고서는 `--direct-evidence .../random300_v2/results.json --out radius-data/liquidation/deliverables-v9-liquidation` 의 v9 보고서이고, 단계는 v8 과 같습니다(무작위 300개에 청산 거래가 없음).

직접 근거 검증기 결과만 주소 선별 단계에 반영하려면 4번에 `--direct-evidence radius-data/direct_evidence/random300_v2/results.json` 을 붙이고 `--out` 을 다른 폴더(`deliverables-v8-direct`)로 줍니다(약 90초). 이 입력이 있어야 아비트라지 단계가 열립니다. 저장된 결과는 정황 강함 9, 에피소드 근거 16, 자동화 의심 123, 판정 보류 61, 근거 부족 91 입니다. 검증기 v1 결과(`random300/results.json`)로 만든 이전 묶음은 `deliverables-v7-direct`(정황 강함 4, 에피소드 근거 5, 자동화 의심 127, 판정 보류 61, 근거 부족 103)입니다.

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
| 주소 선별 보고서 묶음 | `radius-data/random300/deliverables-v6/` (검증기 반영본 `deliverables-v8-direct/`, 이전 v1 반영본 `deliverables-v7-direct/`, 검증기 v2 + 청산 판정 반영본 `radius-data/liquidation/deliverables-v9-liquidation/`, 화면이 쓰는 검증기 v3 + 청산 판정 반영본 `radius-data/liquidation/deliverables-v10-direct-v3/`) | 제외 |
| 청산 판정 | `radius-data/liquidation/<실행>/results.json`, `masked-summary.md`, 캐시 `radius-data/liquidation/cache/` | 제외 |
| 샌드위치 탐지 | `radius-data/sandwich/<실행>.json`, `summary.json`, `requests_log.jsonl`, 캐시 `cache/{base,eth}/` | 제외 |
| 규칙 vs 학습 모델 | `radius-data/model/` (`results.json`, `predictions.csv`, `features.csv`, `sklearn_hgb/`, `without_run1/`) | 제외 |
| 운영 주체·행동 패턴 | `radius-data/operator/` (`graph.json`, `patterns.json`, `requests_log.json`, `cache/`) | 제외 |
| 재현 검증·점수 보정 | `radius-data/repro/` (`repro_check.json`, `calibration_*.json`, `known_arb5_raw/`, `cache/`) | 제외 |
| 검토 루프 | `radius-data/review/` (`review_list.csv`, `review_key.json`, `cache/`), 서버 기록 `site-server/state/reviews/*.jsonl` | 제외 |
| 직접 근거 검증기 | `radius-data/direct_evidence/<실행>/results.json`, `masked-summary.md`, 공유 캐시 `radius-data/direct_evidence/cache/` | 제외 |
| 정답셋 | `radius-data/answer_set/` (`candidates.json`, `tx_hashes.txt`, `label_sheet.csv`, `predictions.json`, 캐시 `raw/`) | 제외 |
| 판정 기준 v2 | `data-pipeline/criteria_case_results.json`, `data-pipeline/CRITERIA_CASE_RESULTS.md` | 포함 |
| 화면 자료 | `mockup-data/screen_review.json`, `verify_expected.json`, `direct_evidence.json`, `answer_set_eval.json`, `liquidation.json`, `sandwich.json`, `model_compare.json`, `operator_graph.json`, `patterns.json`, `calibration.json`, `review_items.json`, `review_suggestions.json` (주소는 규칙대로 가림) | 포함 |
| 사이트 | `site/index.html`, `site/story.html` | 제외 (빌드 결과) |

### 3.6 화면 자료 다시 만들기와 사이트 빌드

분석 코드를 고친 뒤에는 이 순서를 지켜야 합니다. 순서를 건너뛰면 예전 코드 기준의 "일치"가 화면에 남습니다. 자세한 설명은 `mockup-data/VERIFY.md` 에 있습니다.

```bash
# 1) 주소 선별: 3.3절 1~5번
# 2) 화면용 주소 검사 결과 (mockup-data/screen_review.json)
python3 mockup-data/export_screen_review.py   # 기본 입력 radius-data/liquidation/deliverables-v10-direct-v3/review_report.json
# 2-1) 검증기 화면 자료와 정답셋 평가 (mockup-data/direct_evidence.json, answer_set_eval.json)
python3 mockup-data/export_direct_evidence.py
python3 mockup-data/export_direct_flows.py   # 거래별 흐름 그래프 (direct_flows.json, 캐시만 읽음. 빌드가 site/flows/ 로 나눈다)
python3 data-pipeline/evaluate_answer_set.py --data radius-data
# 3) 판정 기준 v2 사례: 3.3절 11~12번
# 4) 기대값 (mockup-data/verify_expected.json). radius-data 가 있는 PC 에서 실행
python3 mockup-data/verify_expected.py
# 4-1) 최종 확장 화면 6개 (3.7절)
# 5) 빌드와 테스트
bash deploy/build.sh
cd data-pipeline && python3 -m pytest -q && cd ..
python3 -m unittest discover -s llm-baseline
for f in mockup-data/test_*.js; do node "$f" || exit 1; done
```

확인한 결과: `export_screen_review.py` 는 내보낸 시각만 다르고, `verify_expected.py` 는 생성 시각만 다르며 검사 34개 중 3개 제외입니다. `deploy/build.sh` 는 약 2초 걸립니다.
data-pipeline 테스트 232개 통과, llm-baseline 테스트 22개 통과, node 테스트 5개 모두 통과했습니다(2026-11-12, 검증기 v2). 최종 통합 뒤(2026-11-14)에는 data-pipeline 테스트 442개, node 테스트 파일 12개가 모두 통과했습니다.

`deploy/build.sh` 는 완전히 오프라인이 아닙니다. 주소 프로필의 논스를 공개 RPC 에 물어보며, 실패하면 그 값을 비워 두고 빌드를 계속합니다.

### 3.7 최종 확장 화면 자료 다시 만들기 (오프라인)

모두 저장된 원문 캐시만 읽어 네트워크·키가 필요 없습니다. 저장소 루트에서 실행하고 `R=radius-data` 로 둡니다(워크트리에서는 원래 체크아웃의 `radius-data` 절대 경로). 2026-11-14 통합 때 아래를 모두 다시 돌려, 생성 시각 말고는 저장된 결과와 같고 새 요청이 0건인 것을 확인했습니다. 예외로 `calibration_sources.json` 의 `code_sha256` 은 `screen_scoring.py` 해시만 다릅니다(청산 단계를 더해 파일이 바뀜). 라벨·분할·보정 결과는 같습니다.

| 화면 | 명령 | 확인한 결과 |
| --- | --- | --- |
| 청산 (`#/liquidation`) | `python3 data-pipeline/liquidation.py --results $R/direct_evidence/known_arb5_v2/results.json --out $R/liquidation/known_arb5 --cache $R/liquidation/cache --base-cache $R/direct_evidence/cache --offline` (`controls_v2`→`controls`, `random300_v2`→`random300` 도 같은 방식, 정답셋은 `--results $R/answer_set/predictions_v2.json --out $R/liquidation/answer_set --base-cache $R/answer_set/raw`) → `python3 mockup-data/export_liquidation.py` | 알려진 5개 청산 거래 65건: 검증 42 · 보류 23. 나머지 실행은 청산 거래 0건 |
| 주소 단계 (청산 반영) | 3.3절 표 아래의 v10 보고서 명령 → `python3 mockup-data/export_screen_review.py` | 121 / 85 / 61 / 24 / 9 (검증기 v3. v9 보고서는 123 / 91 / 61 / 16 / 9) |
| 샌드위치 (`#/sandwich`) | `python3 data-pipeline/sandwich.py --root $R --offline --out $R/sandwich/v4` → `python3 mockup-data/export_sandwich.py --root $R --reviews <검토 서버의 site-server/state/reviews>` | 약 17초. v4 상태: 이더리움 후보 58건(샌드위치 58), Base 1시간 후보 4건(아님 2 · 보류 2). 사람 검토 68건 |
| 모델 비교 (`#/model`) | `python3 data-pipeline/model_compare.py --data $R` (다른 구현: `--gbdt sklearn --out $R/model/sklearn_hgb --screen -`, 1회차 제외: `--exclude-run blind_v2_run1 --out $R/model/without_run1 --screen -`) | 평가 거래 782건. lightgbm 이 없으면 기본 명령이 sklearn 값을 냅니다 |
| 운영 주체 (`#/operators`) | `python3 data-pipeline/operator_graph.py --data $R --offline --public mockup-data/operator_graph.json` → `python3 data-pipeline/patterns.py --data $R --public mockup-data/patterns.json` | 노드 24,854 · 간선 80,811 · 운영 주체 후보 18 · 이상 표시 19/300 (검증기 v3 결과, 2026-12-04. v2 결과로는 노드 24,747 · 간선 80,406) |
| 검토 (`#/review`) | `python3 data-pipeline/review_items.py --data $R --out $R/review --offline` | `review_items.json`·`review_suggestions.json` 바이트 동일 |
| 재현·보정 (`#/calibration`) | `python3 data-pipeline/calibration_labels.py --data $R --offline` → `python3 data-pipeline/calibrate_screen.py --report $R/repro/calibration_population.json --labels $R/repro/calibration_labels.json --output $R/repro/calibration_result.json --stage-report $R/liquidation/deliverables-v10-direct-v3/review_report.json --direct-evidence $R/direct_evidence/random300_v3/results.json` → `python3 data-pipeline/repro_check.py --data $R` → `python3 mockup-data/export_calibration.py` | 재현 검사 1,503/1,503 (독립 재계산 73 + 보고서 검증기 1,430). 보정 결론은 현재 값 유지 |

순서: 판정 코드(`REQUIRED_CODE` 9개 파일)를 고쳤다면 3.3절 표 아래의 v10 보고서를 먼저 다시 만들고 → `export_screen_review.py` → `repro_check.py` → `export_calibration.py` 순서로 돌립니다. 그러지 않으면 재현 검사의 `code_sha256:*`·`source_sha256` 이 실패합니다(의도한 동작). 운영 주체 화면은 `screen_review.json` 의 단계를 읽으므로 단계가 바뀌면 다시 돌립니다.

사람 라벨을 평가에 반영할 때는 커밋된 `answer_set_eval.json` 을 덮어쓰지 않도록 다른 출력 경로를 줍니다: `python3 data-pipeline/evaluate_answer_set.py --data $R --human-labels review_labels.csv --out <다른 경로>`. 그대로 덮어쓰면 46/46 고정 테스트가 실패합니다. 사람 라벨로 화면 숫자를 바꾸기로 정하면 테스트 기대값과 문서를 함께 고칩니다.

온라인 수집(키 필요)은 각 명령에서 `--offline` 을 빼고 `RADIUS_ENV_FILE=<.env 경로>` 를 줍니다. 캐시에 없는 요청만 보내고, 새 응답은 각 갈래 폴더의 캐시(`radius-data/<갈래>/cache`)에만 씁니다. 기록된 요청 수는 청산 새 응답 592건, 샌드위치 캐시 응답 4,431건(Base 3,315 / 이더리움 1,116), 운영 주체 1,205건, 보정 라벨 10건, 검토 161건(76건 세트: 블록 67 + 토큰 `eth_call` 94)입니다.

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
| `Offline cache miss: <메서드> …` | `--offline` 인데 필요한 응답이 캐시에 없습니다. `--cache` 경로가 맞는지 확인하고, 맞으면 키를 주고 온라인으로 한 번 돌립니다. `direct_evidence.py` 실행(`--targets`·`--tx-list`)은 멈추지 않고 그 응답이 필요한 관문을 보류로 두며, 빠진 요청을 거래마다 `offline_cache_misses` 에 남깁니다 |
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
| 화면에 "직접 근거 검증기 비활성이라 구조상 0" 이 보임 | 화면 자료를 검증기 결과 없이 만든 보고서(v6 등)로 내보냈기 때문입니다. 아비트라지 주소가 없다는 뜻이 아닙니다. `export_screen_review.py` 기본 입력(v9)으로 다시 내보냅니다 |
| `repro_check.py` 에서 `code_sha256:*` 또는 `screen:source_sha256` 실패 | 판정 코드를 고친 뒤 v9 보고서와 `screen_review.json` 을 다시 만들지 않았습니다. 3.7절 순서대로 다시 만듭니다 |
| `model_compare.py` 가 `No module named numpy` 로 멈춤 | numpy·scikit-learn 이 없습니다(3.1절). 다른 화면 자료는 영향이 없습니다 |
