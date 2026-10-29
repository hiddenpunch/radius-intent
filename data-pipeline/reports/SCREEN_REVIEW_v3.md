# 주소 선별 리뷰 반영 v3

`address-screen-v3-review`는 공개 전송 이력의 **선별 신호**를 계산한다. 아비트라지
검증기나 정답 라벨러가 아니다. `arbitrage-criteria-v2`의 에피소드·수익원 검증은
별도로 수행해야 한다.

## 변경

- 송신·수신 공통 구간의 잘린 경계 시각도 제외한다. 일부 Transfer만 있는 거래의
  가짜 순증가를 막고, 완전한 행이 없으면 근거 부족으로 반환한다.
- 토큰 `decimals=0`과 decimals 누락을 구분한다.
- 같은 토큰의 양수 송신·수신 순증가를 관측하더라도 전체 자산 손익이나
  아비트라지로 승격하지 않는다. 0원 송신은 왕복 근거에서 제외한다.
- 고빈도는 UTC 날짜별 최대 송신 100건 이상으로 변경한다. 기간 평균과
  100건 이상인 날짜 수를 함께 보존한다.
- 왕복 스왑 봇 → 매수·매도 교대 패턴, 거래소 중계 → 수신 후 송신 패턴,
  주소 위장 공격 → 소액 동일 금액 반복 송신으로 표시한다.
- 활동·상대 집중·교대 매매 보조 점수를 별도 기록한다. 상대 기능 및 EntryPoint
  확인은 이 코드가 하지 않으므로 확정 운영 유형이나 보정된 확률로 읽지 않는다.
- 블록 잔고 기반 ETH 매도 추정의 관측·판단 불가·미관측 건수를 기록한다.
  L1 수수료 누락은 0으로 가정하지 않는다. 내부 전송에 의한 오염 가능성은 남는다.
- 수집 상한 블록, 원본 캐시 해시, 기준 버전, 보고서 생성 코드 해시를 보존한다.
  원본 캐시 재계산에는 API 키가 필요 없다.

## 실행

회사 주소·원문·PDF는 Git 제외 경로에 둔다. 키는 프로젝트 `.env`의
`ALCHEMY_API_KEY`로 읽으며 manifest와 보고서에 저장하지 않는다.

```bash
# 전체 이력 선별: ETH 매도 추정은 별도 보충 가능
python3 data-pipeline/screen_addresses.py radius-data/random300/addresses.txt \
  --out radius-data/random300/review-v3 --workers 4 --eth-back-limit 0 \
  --public-summary radius-data/random300/review-v3/masked-summary.md

# 같은 raw 캐시를 최신 코드로 재계산
python3 data-pipeline/screen_addresses.py radius-data/random300/addresses.txt \
  --out radius-data/random300/review-v3 --offline --workers 4 \
  --public-summary radius-data/random300/review-v3/masked-summary.md

# 대표 주소도 같은 상한 블록을 쓰도록 collection_manifest.json을 공유/복사한다.
python3 data-pipeline/screen_addresses.py radius-data/random300/selected10.txt \
  --out radius-data/random300/selected-v3 --workers 4 --eth-back-limit 200 \
  --public-summary radius-data/random300/selected-v3/masked-summary.md

# Python 환경에 reportlab>=4.2,<5 설치 필요. --font로 한글 TTF 지정 가능.
python3 data-pipeline/build_screen_report.py \
  --all-results radius-data/random300/review-v3/results.json \
  --selected-dir radius-data/random300/selected-v3 \
  --reference radius-data/random300/source_detail.txt \
  --out radius-data/random300/deliverables

python3 -m unittest discover -s data-pipeline
python3 -m unittest discover -s llm-baseline
```

새로 수집한 결과와 과거 보고서의 차이에는 시간·관측 구간 변화도 포함된다.
같은 원본 캐시를 사용하지 않았다면 버그 수정의 효과만으로 설명하지 않는다.
`build_screen_report.py`는 대표 10개를 재선정하지 않고 첨부 문서의 주소를 유지한다.
전체 300개 결과 중 대표 10개는 추가 잔고 조회를 수행한 결과로 교체해 집계한다.
