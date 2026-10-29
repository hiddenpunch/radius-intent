# 선정한 10건 재검토: 검사 기준 및 재현

버전: `address-screen-v4-evidence` / `screen-checks-v1`.
기존 v3 보고서는 `radius-data/random300/deliverables-v3/`에 보존한다.
개인·회사 주소와 원문은 Git 제외 경로에만 둔다.

## 검사 원칙

1. **데이터 품질 먼저**: 지원 범주(external·erc20), 페이지 잘림, 경계 제외,
   ETH 매도 후보의 미조회·판단 불가·원문 미보존을 표시한다. 미조회 0건도
   모든 내부 전송과 프로토콜이 검증됐다는 뜻은 아니다.
2. **조건과 결론을 분리**: 수치 조건 충족, 미충족, 관측 부족을 구분한다.
   매도 후보가 미관측 또는 판단 불가이면 교대 패턴 최종 상태는 보류한다.
3. **반올림 전 값으로 판단**: 전환율은 백분율 소수 둘째 자리로 보여주되
   실제 비교는 원래 값으로 한다. 경계(50% ±1%p)는 재검토 우선순위이며
   정답을 바꾸기 위한 임계값 조정이 아니다.
4. **자동화와 아비트라지를 분리**: 세 보조 신호는 수작업 검토 순서를
   정하기 위한 탐색 점수다. 통계적으로 보정된 확률이 아니다.
5. **아비트라지는 에피소드 단위**: 성공한 거래, 별도 시장, 동일 자산·수량,
   전체 자금 흐름, 순수익, 가격차 수익원, 대안 설명의 7개 항목이 필요하다.
   자동 검사로 확인되지 않은 항목은 pending으로 둔다. ERC-721 전송을 동반한
   WETH 수령은 NFT 취득 원가도 확인해야 한다.
6. **평가 대상 고정**: 10개는 원래 선정 주소를 유지한다. 무작위 추출된 10개나
   대표성이 검증된 표본이라고 주장하지 않는다. 선정 표본으로 전체 정확도·재현율을
   계산하지 않는다. 기준 조정용 사례와 성능 평가용 사례는 분리해야 한다.

## 임계값

`screen_checks.THRESHOLDS`는 현행 선별 규칙의 명시적 기준표다.
하루 최대 100건, 상대 집중 80%(20건 이상), 균등도 0.9(50건·7일 이상),
매매 추정 30건·방향 균형 35%·전환 50%를 그대로 유지한다.
이 값들의 탐지 정확도는 아직 검증되지 않았다. 담당자 라벨을 받은 이후
별도 검증 사례에서 민감도와 오탐·미탐을 평가하고 버전을 올린다.

## 저장되는 증거

- `selected-v4/raw/*.json`: 전송 원문, 매도 후보별 영수증 원문, 직전·해당 블록
  잔고 응답, 블록 번호, 가스비, 계산 결과, 조회 시간, 판단 불가 이유.
- `selected-v4/gain_sources/*.json`: 순증가 8건의 거래·영수증 원문 및 추적 조회 상태.
  추적을 받지 못한 경우 ETH 손익을 0으로 가정하지 않는다.
- `gain_audit.json`: 원문에서 재계산한 ERC20 변화, ERC-721 형식 전송,
  지원하는 Swap 형식, 영수증 성공·거래 대조, 확인하지 못한 항목.
- `review_report.json`: 주소별 결과, 관측 범위, 출처·코드 해시, 검사 상태.
- `담당자_검사표.json`: 주소별 7개 필수 항목과 검토자·거래·판정 이유 입력 양식.
  입력 양식 작성 자체가 정답 검증을 의미하지 않는다.
- `검증결과.json`: 캐시 해시·코드 해시·수치 재현·잔고 계산·영수증 대조 결과.
  이 파일은 경제적 수익원이나 자동화 의도를 자동 인증하지 않는다.

ERC-721 이벤트 형식은 [공식 EIP-721](https://eips.ethereum.org/EIPS/eip-721)을 따른다.
이벤트 형식 검사는 계약 전체의 표준 준수를 보증하지 않는다.

## 실행

```bash
# 수집 기준 블록·전송 원문을 유지한 채, 모든 후보의 잔고/영수증 보충
python3 data-pipeline/screen_addresses.py radius-data/random300/selected10.txt \
  --out radius-data/random300/selected-v4 --workers 4 --eth-back-limit 10000 \
  --public-summary radius-data/random300/selected-v4/masked-summary.md

python3 data-pipeline/audit_screen_gains.py \
  --selected-dir radius-data/random300/selected-v4 \
  --addresses radius-data/random300/selected10.txt

# 아래부터는 네트워크 없이 재현 가능. PDF에는 reportlab>=4.2,<5 필요.
python3 data-pipeline/audit_screen_gains.py \
  --selected-dir radius-data/random300/selected-v4 \
  --addresses radius-data/random300/selected10.txt --offline

python3 data-pipeline/build_screen_report.py \
  --all-results radius-data/random300/review-v3/results.json \
  --selected-dir radius-data/random300/selected-v4 \
  --reference radius-data/random300/source_detail.txt \
  --out radius-data/random300/deliverables-v4

python3 data-pipeline/validate_screen_review.py \
  --report radius-data/random300/deliverables-v4/review_report.json \
  --raw-dir radius-data/random300/selected-v4/raw \
  --output radius-data/random300/deliverables-v4/검증결과.json

python3 -m unittest discover -s data-pipeline
python3 -m unittest discover -s llm-baseline
```
