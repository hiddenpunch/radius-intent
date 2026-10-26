"""screen_addresses 의 변환·근거 계산을 네트워크 없이 확인한다."""
import unittest

import screen_addresses as sa

A = "0x00000000000000000000000000000000000000aa"
POOL = "0x00000000000000000000000000000000000000bb"


def t(h, ts, cat, frm, to, raw, asset="ETH", dec="0x12"):
    return {"hash": h, "category": cat, "from": frm, "to": to, "asset": asset, "value": None,
            "rawContract": {"value": hex(raw), "decimal": dec}, "metadata": {"blockTimestamp": ts}}


class ToRows(unittest.TestCase):
    def test_own_swap_and_incoming(self):
        d = {"address": A, "code": "0x",
             "out": [t("0x1", "2026-10-25T00:00:00.000Z", "external", A, POOL, 10**17),
                     t("0x1", "2026-10-25T00:00:00.000Z", "erc20", A, POOL, 5 * 10**6, "USDC", "0x6")],
             "in": [t("0x1", "2026-10-25T00:00:00.000Z", "erc20", POOL, A, 6 * 10**6, "USDC", "0x6"),
                    t("0x2", "2026-10-25T01:00:00.000Z", "external", POOL, A, 10**16)]}
        rows = sa.to_rows(d)
        self.assertEqual([r["h"] for r in rows], ["0x1", "0x2"])
        own, inc = rows
        self.assertTrue(own["out"])
        self.assertEqual(own["m"], "swap")  # 내가 보낸 거래에서 토큰이 오가면 swap 으로 근사
        self.assertEqual(own["wei"], str(10**17))
        self.assertEqual(sorted(own["tok"]), [["+", "USDC", 6.0], ["-", "USDC", 5.0]])
        self.assertFalse(inc["out"])
        self.assertEqual(inc["peer"], POOL)

    def test_same_token_gain_flag(self):
        d = {"address": A, "code": "0x", "out": [], "in": []}
        rows = [dict(t="2026-10-25T00:00:00", out=True, m="swap", wei="0", peer=POOL, pn="", pc=False,
                     tok=[["-", "USDC", 5.0], ["+", "USDC", 5.2]], ok=True, h="0x1")]
        f = sa.extra_flags(rows, d)
        self.assertEqual(f["same_token_gain_txs"], 1)

    def test_delegated_code(self):
        d = {"address": A, "code": "0xef0100" + "11" * 20, "out": [], "in": []}
        self.assertEqual(sa.extra_flags([], d)["code"], "eip7702_delegated")


class Reasons(unittest.TestCase):
    def test_no_signal_has_no_reasons(self):
        res = {"rules": {"verdict": "판정 보류", "lookalike": {"hit": False}}, "flags": {}}
        self.assertEqual(sa.reasons(res), [])

    def test_codes_and_text(self):
        res = {"rules": {"verdict": "왕복 스왑 봇", "lookalike": {"hit": True, "n": 3}},
               "flags": {"high_frequency": True, "out_per_day": 120.0}}
        codes = [c for c, _ in sa.reasons(res)]
        self.assertEqual(codes, ["규칙: 왕복 스왑 봇", "고빈도 송신", "위장 주소 접촉"])


if __name__ == "__main__":
    unittest.main()
