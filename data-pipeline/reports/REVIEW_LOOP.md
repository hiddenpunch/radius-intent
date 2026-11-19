# 검토 루프: 사람이 사이트에서 정답 라벨을 남기고 평가에 반영하기

2026-11-14 처음 쓰고, 2026-11-19 에 검토 세트를 76건 네 층으로 바꿨다(이전 정답셋 30건 세트는 사람 라벨이 0건이라 대체했다). 코드: `data-pipeline/review_items.py`, `data-pipeline/review_labels.py`, `data-pipeline/review_eval.py`(채점), `site-server/server.py`(`/api/review`), `mockup-data/app/js/76-review.js`(화면 `#/review`), `data-pipeline/evaluate_answer_set.py --human-labels`.
상세 명세는 `docs/SPEC.md` 2.21절, 사용법은 `docs/USER_MANUAL.md` 2.14·3.7절. 주소는 앞 6자·끝 4자만 적는다. 거래 해시는 무작위 300개 주소의 공개 거래라 전체를 적는다.

## 1. 왜 하나

지금 정답셋 라벨은 사람이 확인한 라벨이 아니다. 검증기 코드를 보지 못한 별도 판정기가 붙이고, 판정이 갈린 58건만 원문으로 다시 판정한 **예비 라벨**이다(`EVALUATION.md`).
그래서 v2 검증기의 숫자(예비 라벨 일치(통과 중) 46/46, 예비 라벨 아비트라지 중 찾은 비율 46/71)도 "예비 라벨 기준"이다. 예비 라벨은 AI 가 붙였고 사람이 확인하지 않았다. 이 숫자는 성능이 아니라 AI 라벨과의 일치다. 이 작업은 사람이 거래를 직접 보고 라벨을 남기면, 그 라벨이 평가에서 가장 먼저 쓰이도록 길을 만든 것이다.

## 2. 검토할 76건은 이렇게 골랐다

모집단은 정답셋이 아니라 **무작위 300개 주소의 거래 13,251건**(검증기 v2 결과)이다. 네 층에서 뽑았다(시드 20261120, 층마다 시드에 층 번호를 더함).

| 층 | 건수 | 뽑는 곳 | 모집단 | 송신 주소 |
| --- | --- | --- | --- | --- |
| `validated` 검증 통과 | 30 | v2 `arbitrage_validated` 에서 무작위 | 521 | 18 |
| `not_arbitrage` 해당 없음 | 16 | v2 `not_arbitrage` 중 스왑 이벤트 2개 이상인 거래에서 무작위 | 8,097 중 232 | 9 |
| `hold_top` 모델 점수가 높은 보류 | 15 | 보류 우선순위 모델(`HOLD_RANKER.md`)의 LightGBM 순위 위에서부터 | 보류 4,633 | 9 |
| `hold_random` 무작위 보류 | 15 | v2 `hold` 에서 무작위, `hold_top` 과 겹치지 않게 | 보류 4,633 | 13 |
| 합계 | 76 | | | |

- **송신 주소 하나에서 층마다 최대 3건**이다. 한 봇의 거래로 층이 채워지지 않게 하려는 것이다. `hold_top` 은 순위 순으로 내려가며 이 제한에 걸리면 건너뛰는데, 이번에는 1~15위가 모두 제한 안이라 건너뛴 거래가 없다.
- `not_arbitrage` 는 송금 같은 뻔한 거래를 피하려고 스왑 이벤트가 2개 이상인 거래만 모집단으로 했다(영수증 로그의 스왑 이벤트 수, 해석 성공 여부와 무관). 그 거래가 232건이라 16건을 모두 거기서 뽑았다. 스왑 1개 쪽에서 채운 거래는 0건이다(모자라면 채우도록 코드에 있고, 채운 수는 `run.json` 에 남는다). 이 층의 대상은 '스왑 2개 이상' 거래라 해당 없음 8,097건 전체의 대표 표본이 아니다.
- 같은 입력이면 같은 76건, 같은 순서다(결정적). 화면 순서는 별도 시드로 섞어서 층이 드러나지 않는다.
- 화면 자료(`mockup-data/review_items.json`)에는 층, 검증기 상태, 모델 점수·순위가 **없다.** 그 정보는 레포 밖 `radius-data/review/review_key.json` 에만 있다. 이전 30건 세트의 키·목록·실행 기록은 같은 폴더의 `v1/` 에 옮겨 두었다.
- **가린 것**: 비공개 주소(known_arb5 5개와 그 컨트랙트, 대조군)는 화면 자료에서 `0x1234…abcd` 형태로 가린다. 이번 76건에는 그런 주소가 5개 나왔고 모두 가렸다(7건의 거래에 나오고, 그중 6건은 보낸 EOA 가 가린 주소다).
- 76건 중 10건은 정답셋 키에도 들어 있다(300개 주소 쪽 9건, 정답셋 1건). 사람 라벨이 들어오면 `evaluate_answer_set.py --human-labels` 에서 그 10건의 예비 라벨을 사람 라벨이 대신하고, 나머지 66건은 `not_in_key` 로 세어 정답셋 지표에 섞이지 않는다.

**검토자는 이 절을 읽지 않고 시작해도 된다.** 거래마다 판단은 따로 한다.

## 3. 검토 순서 (정아님용)

1. 사이트에서 `#/review` 를 엽니다. 이름을 적고, 따로 받은 **검토 토큰**을 넣습니다. 토큰은 창을 닫으면 지워집니다.
2. 목록에서 거래를 하나 엽니다(R01 부터 순서대로 권장). 목록 위의 `n/76 저장`이 진행 상황입니다. 화면 위에서부터 읽습니다.
   - 거래 요약: 성공/실패, 블록·시각, 보낸 EOA, 호출 컨트랙트, 가스비(L2 실행비 + L1 데이터비)
   - 스왑 순서: 로그 순서대로 어느 시장에서 무엇을 넣고 무엇을 받았는지
   - 토큰 이동: 모든 Transfer 로그. 보낸 EOA·호출 컨트랙트가 낀 줄에 표시가 붙습니다
   - 이벤트와 보낸 쪽 순변화: 청산·플래시론·유동성 이벤트, 토큰 순변화
   - 모자라면 'Basescan 에서 열기'로 원문을 봅니다(특히 네이티브 ETH 이동)
3. `docs/LABEL_GUIDE.md` 순서대로 판단합니다. 실패면 아님 → 청산 이벤트면 청산 → 출발 토큰이 안 돌아오면 아님, 유동성 회수로 돌아오면 유동성 회수 → 보낸 쪽 순증가가 가스비보다 크면 아비트라지 → 확신이 없으면 판단 불가(이유를 메모에).
4. **서버에 저장**을 누릅니다. 서버가 꺼져 있거나 토큰이 없으면 **CSV 용으로 확정**을 누르고, 다 끝난 뒤 목록에서 **CSV 내려받기**로 받은 파일을 보내 주세요.
5. 저장하면 내 라벨과 저장 경로가 보입니다. 검증기 판단은 어느 화면에서도 보이지 않습니다. 저장한 라벨은 화면에서 고칠 수 없으니, 고칠 일이 있으면 알려 주세요.
6. 한 건에 5~10분, 76건이면 6~13시간 정도로 봅니다. 나눠서 해도 됩니다. 중간에 멈춰도 됩니다. 쓰던 것은 입력할 때마다 이 브라우저에 초안으로 남습니다('초안만 저장'을 눌러도 됩니다).
7. **CSV 용으로 확정**한 기록은 내려받기 전까지 이 브라우저에만 있습니다. 목록에 '내려받지 않은 기록 N건'이 보이면 그날 끝내기 전에 **CSV 내려받기**를 눌러 두세요. 시크릿 창은 닫으면 기록이 사라집니다.

### 검토 목록 76건

| 번호 | 내부 번호 | 거래 (Basescan) | 블록 | 스왑 | 토큰 이동 |
| --- | --- | --- | --- | --- | --- |
| R01 | RV041 | [`0x6c8489dd…59ba`](https://basescan.org/tx/0x6c8489ddb84123293e1613653ee8103ef116e4cd52490ed18db4e34e349d59ba) | 53,182,309 | 0 | 1 |
| R02 | RV002 | [`0x0175af21…1ac0`](https://basescan.org/tx/0x0175af2143fdff8ab654af1c05d2e96b008399a3caf0700e1030d2de0d1b1ac0) | 53,178,248 | 0 | 5 |
| R03 | RV031 | [`0x51146ef7…d606`](https://basescan.org/tx/0x51146ef74ce328188776cbcbe6f72540311c1f4a920c400209c143cfc9bbd606) | 53,178,306 | 2 | 4 |
| R04 | RV042 | [`0x6d1c2ea4…4aea`](https://basescan.org/tx/0x6d1c2ea43cde9d2d1091ab134def58d1df48b5fc2e6868158c354ba003404aea) | 53,181,998 | 2 | 4 |
| R05 | RV032 | [`0x540dd171…a8b5`](https://basescan.org/tx/0x540dd171978f6259e718788493f94d98fef94c6cf39e692333cd09da6a59a8b5) | 52,976,331 | 2 | 4 |
| R06 | RV072 | [`0xe995838b…e153`](https://basescan.org/tx/0xe995838ba6d2a234b047e25166c0e230a7d5bd9da2b1d33b81abb1ebe2d8e153) | 53,181,872 | 3 | 7 |
| R07 | RV006 | [`0x0ebb7a48…0640`](https://basescan.org/tx/0x0ebb7a48737089761c76f1e08ad257b76cff6727077467d86fe944c029280640) | 53,179,588 | 2 | 4 |
| R08 | RV037 | [`0x63fabb59…72fa`](https://basescan.org/tx/0x63fabb59a496f439e8f87aff27cc351b0a48b55247fa922dd0755cb8abf272fa) | 53,182,099 | 2 | 5 |
| R09 | RV054 | [`0xa8a68656…2bb9`](https://basescan.org/tx/0xa8a68656ca4bcb43a4c1e2caeb076ebd33e13ddac43fe76b3a61fd458f602bb9) | 53,179,700 | 2 | 4 |
| R10 | RV016 | [`0x34067aef…5854`](https://basescan.org/tx/0x34067aef347f7f4ccb2470f14de1eceb7e73e6c253bc338012b44b1a6ee95854) | 53,175,530 | 2 | 3 |
| R11 | RV061 | [`0xbef9a9d2…673b`](https://basescan.org/tx/0xbef9a9d2cb48389741584a9bd2a67b81982e73136e1c87eeb4fa0b762f76673b) | 53,128,051 | 0 | 8 |
| R12 | RV030 | [`0x4f4a3315…f27a`](https://basescan.org/tx/0x4f4a3315de29389a8cff810debdd5f192f7dbcd714b542005c169b0bca22f27a) | 53,175,850 | 2 | 3 |
| R13 | RV049 | [`0x8d0b53a3…2eae`](https://basescan.org/tx/0x8d0b53a3da05a938b24846bf9b5ccb2b4a112d2166c741e529c254e2ab142eae) | 53,175,027 | 4 | 8 |
| R14 | RV005 | [`0x0c07e687…b71a`](https://basescan.org/tx/0x0c07e68749e390fa0c38778b7a08e457be35b5829321ce616b641a7e97adb71a) | 53,157,514 | 3 | 6 |
| R15 | RV044 | [`0x75c79c7f…a96d`](https://basescan.org/tx/0x75c79c7f8a472daf94f631405ff5998e7967fb5baa1d2b3d527ec92b8506a96d) | 53,168,659 | 2 | 6 |
| R16 | RV033 | [`0x574428a4…3c63`](https://basescan.org/tx/0x574428a4e10aebcff9862b59bb1a70adef2019a35a299c85b7077b346d193c63) | 53,177,754 | 2 | 4 |
| R17 | RV064 | [`0xccff4dd7…e842`](https://basescan.org/tx/0xccff4dd7586646cd692e39a6362c5f29a421761f07d571d1813079257005e842) | 53,180,260 | 2 | 4 |
| R18 | RV012 | [`0x218d9ff7…584a`](https://basescan.org/tx/0x218d9ff7ee244c53acb6ebc8ea15eeddb02fb7d3e69e0145be58a934644a584a) | 53,159,844 | 2 | 3 |
| R19 | RV028 | [`0x4cbebed5…8138`](https://basescan.org/tx/0x4cbebed580c51a668e0769ab56cb1d8e36949e6ade589f25a36608cfef378138) | 53,180,297 | 2 | 4 |
| R20 | RV017 | [`0x3473bef0…830f`](https://basescan.org/tx/0x3473bef0fc5ecd20cb5f1351d0386b90d2fc4a84abf030ecc1bca67e9269830f) | 53,181,166 | 2 | 4 |
| R21 | RV009 | [`0x19fe2ef8…da0f`](https://basescan.org/tx/0x19fe2ef820af402daba1aef7608c2b4d58cceecea42d719c2237acb2c6f2da0f) | 53,181,046 | 2 | 4 |
| R22 | RV062 | [`0xbf737c19…1c1f`](https://basescan.org/tx/0xbf737c19f923cec45c685cac4904eb0f785c86e668f5217b613c17c2419a1c1f) | 53,160,129 | 2 | 3 |
| R23 | RV051 | [`0x8f48d119…bbf6`](https://basescan.org/tx/0x8f48d1198eee09b555af5e4a8f2f610b5d46cafe4922941b0b3b099c09f5bbf6) | 53,163,553 | 2 | 3 |
| R24 | RV067 | [`0xdce5188d…f350`](https://basescan.org/tx/0xdce5188df9a075434b8c0f0de91e30013036e93b862e6881e6d431f02ea6f350) | 53,176,703 | 2 | 1 |
| R25 | RV073 | [`0xf246a9af…c6a0`](https://basescan.org/tx/0xf246a9af1825b76e5081fdf63bfdc5255f9f3e4bb12adae7d59a01258954c6a0) | 53,172,680 | 2 | 4 |
| R26 | RV075 | [`0xfbe9eebb…7c28`](https://basescan.org/tx/0xfbe9eebb7245266bc79994ec499bcfa1f0607d248b1372c96278b41d4ae37c28) | 53,178,907 | 2 | 3 |
| R27 | RV074 | [`0xfa1f8e5f…e5b8`](https://basescan.org/tx/0xfa1f8e5fb2ed851f24715ceab1cdc093e6af863c43a9a34dbe299204436de5b8) | 53,181,423 | 2 | 4 |
| R28 | RV069 | [`0xdee611d0…3c57`](https://basescan.org/tx/0xdee611d0c9c68e1a1d6bd4013a7c392f2832b51543862ba2dd2e6dca77053c57) | 53,156,401 | 2 | 3 |
| R29 | RV038 | [`0x657070c8…c50f`](https://basescan.org/tx/0x657070c85ddcd688850ed56ea362a7af38c89e924ed5cd32a02cbf626aaec50f) | 53,170,480 | 2 | 3 |
| R30 | RV013 | [`0x231a2395…c5dd`](https://basescan.org/tx/0x231a2395aefaa8705614782159b2425a034357840440193cd0386f6e1f55c5dd) | 53,181,330 | 0 | 2 |
| R31 | RV019 | [`0x39d54886…7028`](https://basescan.org/tx/0x39d548861fb31e58e29b3811695ce0c9a91422b41b905ee261170631dae77028) | 53,151,478 | 2 | 4 |
| R32 | RV068 | [`0xdcebf874…e294`](https://basescan.org/tx/0xdcebf8745f049d6b5b542c70b823ca4d0f44d15793fcfd0d38744f9739d4e294) | 53,181,799 | 0 | 1 |
| R33 | RV020 | [`0x3e09234a…1d8c`](https://basescan.org/tx/0x3e09234a64b37bf44db0b18c7d68514dd9915e2334ebffec13576b3d2e081d8c) | 53,176,883 | 13 | 28 |
| R34 | RV011 | [`0x20966509…f831`](https://basescan.org/tx/0x20966509e2075c1f56191ff18ae1f6a08b687d9cdb1ab6b8701a807b08edf831) | 53,140,539 | 2 | 4 |
| R35 | RV071 | [`0xe4d97720…65d8`](https://basescan.org/tx/0xe4d977208a0b89ae0d6a8c0683d87b8b48c4dd160cec91a0c4860a556b4565d8) | 53,173,732 | 1 | 7 |
| R36 | RV055 | [`0xabe517d3…1a04`](https://basescan.org/tx/0xabe517d30dee3cd1ee260452c7080254eda65677c5440b1c8a81a9af99b61a04) | 53,181,021 | 2 | 4 |
| R37 | RV039 | [`0x65b8cb51…2cd8`](https://basescan.org/tx/0x65b8cb51773f8bfc1a98ce3e711f74c2e9d28e26fa4c9458f42007a048f82cd8) | 53,181,259 | 2 | 4 |
| R38 | RV010 | [`0x1ade58c3…7fc0`](https://basescan.org/tx/0x1ade58c37cdc9174753031ee28e284b08164cce3a952b7bcaa79aa6b6eb27fc0) | 53,073,199 | 0 | 2 |
| R39 | RV065 | [`0xd1b35c04…a74d`](https://basescan.org/tx/0xd1b35c04aeaaf7aee6dc10820d8a2fd42f8001a018ac70cd5b3a61b845c8a74d) | 53,182,140 | 0 | 1 |
| R40 | RV076 | [`0xfe3fd697…afa8`](https://basescan.org/tx/0xfe3fd69763c723d90d841a3cffa988291bd47089efd7d2fa574000590645afa8) | 52,967,993 | 1 | 11 |
| R41 | RV045 | [`0x7aeb5235…ec14`](https://basescan.org/tx/0x7aeb52356bd2e73c23a7ef28dd3ea8424adb301932f2fb084956ec77cb2fec14) | 53,175,028 | 3 | 5 |
| R42 | RV048 | [`0x8b1001d2…21ea`](https://basescan.org/tx/0x8b1001d2ef41afe61827d2bace81347cdb4c069ea7969bc13d44686d832c21ea) | 53,156,823 | 3 | 6 |
| R43 | RV047 | [`0x8a2c998b…fb28`](https://basescan.org/tx/0x8a2c998b5a05679778acb32f2ab5c3ace2cbb9199c93e314c88ad65e4231fb28) | 53,167,871 | 2 | 4 |
| R44 | RV050 | [`0x8e5810cc…e7c9`](https://basescan.org/tx/0x8e5810cc1a2eb2f2c8165ef543c5fd2420d0d3507391d1416b9a098017eee7c9) | 52,947,728 | 2 | 4 |
| R45 | RV024 | [`0x4896a48d…0e6f`](https://basescan.org/tx/0x4896a48d555fb48afa1399330899c8657f7019a7d62225e58288d52a3fd30e6f) | 53,181,038 | 0 | 5 |
| R46 | RV022 | [`0x41fa227a…b5d6`](https://basescan.org/tx/0x41fa227a3af1dd44096f71d5ad88df8d82ac6ce17fdb67a3ee6a5b782f44b5d6) | 53,175,118 | 2 | 6 |
| R47 | RV046 | [`0x87e2109d…289a`](https://basescan.org/tx/0x87e2109d4784ae584fe80574aff7c55e483a1afe95d56863bdf732294323289a) | 53,175,465 | 2 | 2 |
| R48 | RV004 | [`0x03ed618a…5fe2`](https://basescan.org/tx/0x03ed618ae7ad0f5feb641ca4750946bca4de9d4c3c95317f8d3c793ed8385fe2) | 53,179,360 | 1 | 4 |
| R49 | RV027 | [`0x4bc1aa5d…ad62`](https://basescan.org/tx/0x4bc1aa5d7121d790d50fce1d9498cb4abebb2d72230ba26de9550c580489ad62) | 53,174,317 | 1 | 4 |
| R50 | RV025 | [`0x48bf690e…85a1`](https://basescan.org/tx/0x48bf690e72260cc1663f2414c0e6462f372111b5944400d3dea93f33765a85a1) | 53,182,217 | 1 | 4 |
| R51 | RV066 | [`0xd4f44073…8119`](https://basescan.org/tx/0xd4f440733a3c0e452e68d3e7de8e9ccf7f99f0a37d8e9e7d8f2279c789768119) | 53,175,450 | 2 | 3 |
| R52 | RV026 | [`0x4bc08461…74b6`](https://basescan.org/tx/0x4bc084615bf644f3f5080634664e6300a9525e10e662e70d9429a9233a9d74b6) | 53,180,453 | 3 | 6 |
| R53 | RV023 | [`0x44e3a0e5…2c36`](https://basescan.org/tx/0x44e3a0e597b203bac45ca827a65bee15f0c466ceccd8efa83d0d0237dc052c36) | 53,182,103 | 2 | 3 |
| R54 | RV018 | [`0x37fa316a…89f9`](https://basescan.org/tx/0x37fa316aec77b41ca10bf377319587e061ce8a74debc27c385ca897b261189f9) | 53,177,547 | 2 | 4 |
| R55 | RV070 | [`0xe27d3613…9946`](https://basescan.org/tx/0xe27d3613e8160be9c7e8da595a0b4c7f5c87467f4728f7b505d5961c31219946) | 53,142,225 | 3 | 6 |
| R56 | RV014 | [`0x2a484ba5…0682`](https://basescan.org/tx/0x2a484ba5923ce47c8789a3566d9441b3197ba9f01b8de773e96c4168e9ff0682) | 53,176,191 | 2 | 3 |
| R57 | RV008 | [`0x18815112…cc57`](https://basescan.org/tx/0x188151123b71ccfb3d63137724521f5bb2f8200193388e2dc0cb42793ee4cc57) | 53,181,872 | 3 | 7 |
| R58 | RV057 | [`0xace83c73…3d17`](https://basescan.org/tx/0xace83c73a0e8bc159f75aac528a5b7752628129a0a77229fc4701d4eb67d3d17) | 53,181,029 | 1 | 4 |
| R59 | RV058 | [`0xad298840…b988`](https://basescan.org/tx/0xad29884057c17d9222941a7ff1cf5547e2e1c5641d5009c5a8bdddc01ac8b988) | 53,179,974 | 4 | 8 |
| R60 | RV007 | [`0x15466863…2454`](https://basescan.org/tx/0x154668638bf50c5545fa9695676f1c4340c3c203aa99f28e9611e6cf15472454) | 40,924,350 | 0 | 1 |
| R61 | RV015 | [`0x2f87c2ef…74d1`](https://basescan.org/tx/0x2f87c2efcf1dfb4893392579aa7e6747f84ddecba07b6fc1f007592c3a4274d1) | 53,174,685 | 1 | 5 |
| R62 | RV029 | [`0x4d3d01d9…0383`](https://basescan.org/tx/0x4d3d01d9e8226507eaf9e05e74e1fad9d42c5455edc64f46343bc91499980383) | 53,181,762 | 0 | 1 |
| R63 | RV021 | [`0x402b47b6…6190`](https://basescan.org/tx/0x402b47b68d131aeb50835bd9a296bd6ffcc5386f83b9141d1296ba044f806190) | 53,164,390 | 0 | 2 |
| R64 | RV052 | [`0x9ab33283…cf5b`](https://basescan.org/tx/0x9ab33283affe33fac9ad4a40acf9c6046ac55a36ba14c107bd53a184c431cf5b) | 53,182,251 | 2 | 1 |
| R65 | RV003 | [`0x020dccdc…f371`](https://basescan.org/tx/0x020dccdce8b983a5d9efdda441643bc64810c18b6f9e06c92764016546b9f371) | 53,182,346 | 2 | 5 |
| R66 | RV040 | [`0x6acae738…1d73`](https://basescan.org/tx/0x6acae7387f3337c85c52b9b71f6cdcfd1a4b4a7e520f31f0e22a268d02b81d73) | 53,182,008 | 2 | 4 |
| R67 | RV059 | [`0xb29e55a1…e86b`](https://basescan.org/tx/0xb29e55a1f0321d4e10641a5dd23885c4cbd6a3a21843923a4b7301e84a2de86b) | 53,164,009 | 2 | 3 |
| R68 | RV060 | [`0xbe34b0dc…70df`](https://basescan.org/tx/0xbe34b0dc3fab622de4fd720ee61e44fc9d5530da9cbe37a806faee5d17f070df) | 53,182,348 | 1 | 4 |
| R69 | RV056 | [`0xac52c72b…b421`](https://basescan.org/tx/0xac52c72bc19df59a6f65836397925f54c4b890a529025bd5896605444699b421) | 53,182,280 | 2 | 4 |
| R70 | RV034 | [`0x5aee5fdd…f5bf`](https://basescan.org/tx/0x5aee5fdd8f3d1667ff249bb787311468088c02e14cc639d15c7480ce12e0f5bf) | 53,181,020 | 4 | 8 |
| R71 | RV001 | [`0x008aa194…45e3`](https://basescan.org/tx/0x008aa194123d11247a05d30a6ae3f52882670c83b34833386b47a4486ec445e3) | 53,158,720 | 2 | 0 |
| R72 | RV053 | [`0x9f8c8e73…858f`](https://basescan.org/tx/0x9f8c8e73d75d47e7b398d049836e97cb780b940a9520774bef27eb1084d5858f) | 53,167,053 | 3 | 6 |
| R73 | RV036 | [`0x615a7e51…d0ab`](https://basescan.org/tx/0x615a7e51c5c859575dcfa394c61e0d10a65cc8aa7fe7894b6616e37019efd0ab) | 53,182,135 | 2 | 5 |
| R74 | RV035 | [`0x5b11320e…3098`](https://basescan.org/tx/0x5b11320e59e02789ff210500215450db18654395f078c7efbf252ec9551b3098) | 53,162,521 | 1 | 5 |
| R75 | RV063 | [`0xc59afff2…22c9`](https://basescan.org/tx/0xc59afff280aa47ec0057f24bde134712b163073b9f99015796518e925c9e22c9) | 53,182,221 | 0 | 4 |
| R76 | RV043 | [`0x7537b2b7…e734`](https://basescan.org/tx/0x7537b2b7ac910f80c222bede96cd6865818f1a35df6396a2e856ea7e6727e734) | 53,179,094 | 2 | 4 |

76건 모두 성공한 거래이고, 청산·플래시론 이벤트는 0건이다. 해석하지 못한 스왑 로그가 있는 거래는 2건(로그 2개)이다(스왑 열은 해석한 Swap 이벤트 수라서 0인 거래가 12건 있다. 이런 거래는 Basescan 에서 직접 확인한다).
사이트 없이 할 때는 `radius-data/review/review_list.csv`(같은 76건 + 빈 라벨 칸)를 채워서 보내도 된다. 이 파일은 그대로 평가 입력이 된다. 엑셀에서 저장해도 된다: 'CSV UTF-8' 이 가장 안전하고, 한글판 기본 'CSV(쉼표로 분리)'(cp949)도 읽는다. 엑셀이 셀 안 줄바꿈을 CRLF 로 바꿔도 그대로 받는다.

## 4. 라벨은 이렇게 저장되고 평가에 들어간다

- **서버 저장**: 사이트 서버에 `REVIEW_TOKEN` 이 설정됐을 때만 받는다(없으면 503 과 'CSV 내려받기' 안내). 토큰은 요청 헤더로 받고 타이밍 안전 비교를 한다. 라벨 1건은 `site-server/state/reviews/<UTC 날짜>.jsonl` 끝에 한 줄로 붙고, 이미 쓴 줄은 고치거나 지우지 않는다. 줄마다 저장 시각, 라벨 기준 판(`label-guide-v1`), 거래 해시, 라벨, 청산·플래시론 표시, 메모, 검토자가 남는다. 해시 형식·라벨 값·글자 수를 확인하고, 4096 바이트가 넘는 요청과 UTC 하루 300건이 넘는 저장은 받지 않는다.
- **CSV 경로**: 서버가 없을 때 화면이 같은 열의 CSV 를 만든다. 브라우저 저장소에는 초안과 확정 기록(과 내려받았는지 표시)만 두고, 토큰은 두지 않는다. 내려받지 않은 확정 기록이 있으면 목록과 비교 화면에서 건수를 보여 준다. `=`, `+`, `-`, `@` 로 시작하는 메모·이름은 엑셀이 수식으로 읽지 않게 CSV 에서 앞에 `'` 를 붙이고, 평가가 읽을 때 뗀다.
- **채점**: `python3 data-pipeline/review_eval.py --labels <CSV> --key radius-data/review/review_key.json --out radius-data/review/review_eval.json`. 라벨 CSV 와 키(`n, id, tx_hash, layer, verifier, sender, model_rank, model_score`)를 거래 해시로 맞춘다. 키에 있는 거래의 라벨이 0건이면 오류 없이 '검토 대기'를 낸다. 결과:
  - 층별 사람 라벨 분포(arbitrage / not_arbitrage / liquidation / lp_redemption / unclear), 미검토 수, 검토자끼리 다른 라벨을 낸 충돌 수.
  - **`validated` 층**: 사람도 arbitrage 라고 한 비율과 Wilson 95% 구간. 이것이 사람 기준 정밀도다. 어긋난 거래 목록(번호, 줄인 해시, 사람 라벨).
  - **`not_arbitrage` 층**: 사람이 arbitrage 라고 한 건수(검증기가 놓쳤거나 잘못 뺀 것)와 목록.
  - **`hold_top` 대 `hold_random`**: 사람이 arbitrage 라고 한 비율 각각과 구간, 두 비율의 차이, Fisher 정확 검정(양쪽) p 값. 이것이 우선순위 모델을 검증기와 독립적으로 확인하는 숫자다.
  - 검토자가 둘 이상이고 같은 거래를 봤으면 검토자 쌍마다 겹친 건수, 일치 건수, Cohen kappa. 한 명뿐이면 '검토자 1명'이라고만 적는다.
  - `unclear` 는 비율의 분모에서 빼고 따로 센다. 같은 검토자가 같은 거래를 두 번 저장했으면 늦은 것을 쓰고, 검토자끼리 다르게 본 거래는 충돌로 두어 비율에 넣지 않는다.
- **정답셋 평가 반영(기존)**: `python3 data-pipeline/evaluate_answer_set.py --data radius-data --human-labels <CSV>` 도 그대로 동작한다. 사람 라벨이 있는 정답셋 거래는 그것을 가장 먼저 쓰고(사람 > 재판정 > 별도 판정기), 76건 중 정답셋 키 밖인 66건은 `human_review.not_in_key` 로 세기만 한다. 결과 파일의 `human_review` 에 예비 라벨과의 일치율·kappa, 다르게 본 거래, 사람 라벨이 있는 정답셋 거래만으로 본 검증기 정밀도·재현율이 남는다. 이 항목은 이전 30건 세트 때 만든 것이다.
  - 사람이 `unclear`(판단 불가)로 둔 거래는 맨 위 정밀도·재현율에서도 뺀다. 처음에는 검증기가 '아비트라지 검증'으로 낸 거래를 사람이 `unclear` 로 두면 맨 위 정밀도에서 거짓 검증으로 세는 버그가 있었다. 독립 리뷰에서 찾아 고쳤다.
- `--human-labels` 를 주지 않으면 결과 파일은 지금과 **바이트 단위로 같다**(자동 테스트로 확인).

## 5. 이번에 실제로 돌린 것

| 항목 | 결과 |
| --- | --- |
| 76건 고르기·해석 (`review_items.py`) | 76건, 층 30 / 16 / 15 / 15, 송신 주소 수 18 / 9 / 9 / 13, 층 사이 겹침 없음, 주소당 3건 제한 지킴 |
| 새 네트워크 요청 | **161건** (블록 원문 `eth_getBlockByNumber` 67건, 토큰 `symbol()`·`decimals()` `eth_call` 94건, 블록 53,182,362 고정). 영수증은 기존 캐시(`direct_evidence/cache`)에서 읽었다 |
| 오프라인 재실행 (`--offline`) | 새 요청 0건, `mockup-data/review_items.json` 이 바이트 단위로 같음 |
| 화면 자료에서 가린 주소 | 5개 (7건의 거래에 나옴. 6건은 보낸 EOA) |
| 사람 라벨 | **아직 0건.** 사람 기준 정밀도·놓친 건수·모델 상위 대 무작위 비교는 검토가 끝난 뒤 낸다 |

산출물(레포 밖): `radius-data/review/review_list.csv`, `review_key.json`(층·검증기 상태·모델 순위, 검토자에게 주지 않음), `run.json`(161건 요청 기록), `run_offline.json`, `cache/`. 이전 30건 세트는 `radius-data/review/v1/`.

기존 결과는 바뀌지 않았다. `answer_set_eval.json`, `direct_evidence.json` 은 이 작업이 건드리지 않는 파일에서 나온다.

## 6. 한계

- **층별 15~30건이라 구간이 넓다.** 30건이 모두 맞아도 95% 하한은 약 0.89, 30건 중 27건이면 0.74 ~ 0.97 이다. 보류 두 층은 15건씩이라 두 비율의 차이가 실제로 있어도 Fisher 검정 p 가 크게 나오기 쉽다(예: 10/15 대 4/15 에서도 p 는 약 0.07).
- **무작위 300개 주소의 거래에만 해당한다.** 이 숫자를 Base 전체나 다른 주소 집합으로 넓혀 말할 수 없다. `not_arbitrage` 층은 그 안에서도 스왑 이벤트 2개 이상 거래(232건)만 대표한다.
- **검토자는 `docs/LABEL_GUIDE.md` 기준을 쓴다.** 그래서 이 채점으로 확인되는 것은 '검증기가 그 기준을 맞게 적용했는가'뿐이고, 기준 자체가 맞는지는 확인되지 않는다.
- **블라인드는 화면과 화면 자료 기준이다.** 층·검증기 상태·모델 점수는 화면 자료에 없지만, 검토자가 Basescan 등 다른 곳에서 거래 이름이나 주소를 보고 추측하는 것은 막지 못한다.
- 토큰은 검토자 모두가 같은 것을 쓰고, 검토자 이름은 본인이 적는 값이다. 서버는 이름을 확인하지 않는다.
- 화면의 '보낸 쪽 순변화'는 Transfer 로그만 더한 값이다. 네이티브 ETH 이동, 가스비를 비교할 가격, 그 거래에서만 쓰인 다른 실행 주소는 들어 있지 않다(무료 플랜은 trace 를 막는다). 이 부분은 Basescan 에서 직접 확인해야 한다.
- 모델 점수는 보류 거래를 볼 순서일 뿐 판정이 아니다(`HOLD_RANKER.md`). `hold_top` 의 비율이 높아도 그것은 모델이 쓸모 있다는 근거이지 그 거래들이 아비트라지라는 확인이 아니다. 확인은 사람 라벨로만 한다.
- 화면에서 저장한 라벨은 고칠 수 없다. 서버 API 는 같은 거래의 새 기록을 받으므로, 고칠 일이 생기면 운영자가 새 기록을 더한다.
