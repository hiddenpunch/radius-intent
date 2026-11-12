"""Manual judgments after reading the decoded flow (label, reason). Applied on top of the rule pass."""
MANUAL = {
    "B194": ("unclear",
             "0x2a79a5 봇. AERO 순환 잉여는 0x54f5a2 로, cbBTC 순환 잉여 1719 sat 은 WETH 로 바꿔 언랩 후 네이티브 ETH 로 "
             "내보냄. 같은 블록에 이 봇 주소를 건드린 성공 거래가 65건이라 잔액 대조로 ETH 행방을 확인할 수 없음. "
             "같은 봇의 B073/B200/B308 에서는 언랩한 ETH 가 보낸 쪽 밖으로 나간 것이 확인됨"),
    "B260": ("unclear",
             "0x2a79a5 봇. USDC 순환 잉여를 WETH 로 바꿔 언랩(4.15e14 wei). 같은 블록의 다른 성공 거래 때문에 잔액 대조 불가. "
             "같은 봇의 B073/B200/B308 에서는 이 ETH 가 보낸 쪽 밖으로 나감 → 보낸 쪽 순증가를 확정할 수 없음"),
    "B252": ("unclear",
             "WETH(플래시 스왑) → USDC → BD 를 사서 Liquity V2형 Redemption(이벤트 Redemption/TroveUpdated 확인)으로 "
             "wstETH·cbBTC 담보를 받아 WETH 로 되판 상환 차익. 돌아오는 경로가 풀 스왑이 아니라 프로토콜 상환이고, "
             "순증가 6.07e13 wei 가 가스 5.94e13 wei 를 겨우 넘는 수준(1.02배)이라 규칙상 arbitrage 로 확정하지 않음. "
             "청산 이벤트는 아님"),
    "B057": ("lp_redemption",
             "Balancer 플래시론 WETH → DAI → ZDS → MVS(WETH-USDC V3 포지션 지분 토큰)로 산 뒤 MVS 를 소각, "
             "V3 Burn+Collect 로 WETH 가 보낸 쪽에 돌아옴. 출발 토큰이 유동성 회수로 돌아오는 전형"),
}
