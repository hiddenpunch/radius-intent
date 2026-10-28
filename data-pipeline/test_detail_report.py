"""detail_report 의 상세표를 작은 가짜 캐시로 확인한다 (node 헬퍼는 실제로 호출)."""
import pathlib, re, tempfile, unittest

import detail_report as dr
from test_screen_addresses import A, FAKE, POOL, USDC, TKN, X, data, t, ts

H = lambda n: "0x" + f"{n:064x}"  # 실제 길이(66자) 해시


def cache():
    """송신은 10일부터만 있고(잘림), 수신에는 9일의 USDC 와 5일의 위장 주소 0원 송금이 있다."""
    out = [t(H(0xa0 + i), ts(10, i), "external", A, X, 10**16) for i in range(3)]
    inc = [t(H(0xb0 + i), ts(9, 12 + i), "erc20", POOL, A, 10**6, "USDC", "0x6", USDC) for i in range(3)]
    inc.append(t(H(0xc0), ts(5), "erc20", FAKE, A, 0, "USDT", "0x6", TKN))
    return data(out, inc, truncated=(True, False))


class Helper(unittest.TestCase):
    def test_members_from_node(self):
        it = dr.collect(A, cache())
        rm = it["rm"]
        lk = rm["lookalike"]  # 공통 구간 밖(5일)이라도 위장 주소는 전체 행으로 본다
        self.assertEqual([m["h"] for m in lk["members"]], [H(0xc0)])
        self.assertEqual((lk["from"], lk["mimicked"]), ([FAKE], [X]))
        self.assertEqual(set(lk["members"][0]), {"h", "t", "out", "peer", "wei", "m", "tok"})
        fx = rm["fixed"]
        self.assertEqual((fx["wei"], fx["n"], fx["of"]), (str(10**16), 3, 3))
        self.assertEqual(len(fx["members"]), 3)
        self.assertEqual((rm["allday"]["tz"], sum(rm["allday"]["hours"])), ("KST", 3))
        self.assertEqual(rm["allday"]["hours"][9], 1)  # 10일 00시 UTC = 09시 KST
        self.assertEqual(rm["relay"]["pairs"], [])  # 9일 수신은 공통 구간 밖이라 쌍이 없다


class Render(unittest.TestCase):
    def setUp(self):
        self.items = [dr.collect(A, cache())]

    def test_public_has_no_full_address_or_hash(self):
        body = dr.render(self.items, mask=True)
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{40}", body))
        self.assertNotIn("basescan", body)
        self.assertIn(f"`{A[:6]}…{A[-4:]}`", body)
        self.assertIn(f"`{H(0xc0)[:10]}…{H(0xc0)[-4:]}`", body)
        self.assertIn(f"`{FAKE[:6]}…{FAKE[20:24]}…{FAKE[-4:]}` → `{X[:6]}…{X[20:24]}…{X[-4:]}`", body)  # 위장·진짜가 구별된다

    def test_full_has_links(self):
        body = dr.render(self.items)
        self.assertIn(f"https://basescan.org/address/{A}", body)
        self.assertIn(f"https://basescan.org/tx/{H(0xc0)}", body)

    def test_sections(self):
        body = dr.render(self.items, mask=True)
        self.assertIn("## 1. ", body)
        for k in ("고빈도 송신", "한 주소 반복 호출", "24시간 고른 활동", "거래소 중계 지갑", "왕복 스왑",
                  "주소 위장 공격", "위장 주소 접촉", "한 거래 안 같은 토큰 순증가"):
            self.assertIn(f"**{k}**", body)
        self.assertIn("**위장 주소 접촉** (걸림): 1건", body)
        self.assertIn("기록 잘림: 있음 (공통 구간 밖 4행 제외)", body)
        self.assertIn("- 단계: 근거 부족 (활동 강도 0 + 호출 집중 0 + 거래 패턴 0 = 0, 직접 근거 없음, 태그: 위장 주소 접촉(피해 쪽))", body)

    def test_level_text_with_direct_evidence(self):
        res = {"level": "아비트라지 봇 (정황 강함)", "flags": {"same_token_gain_txs": 8},
               "score": {"direct": ["한 거래 안 같은 토큰 순증가"], "tags": [],
                         "automation": {"activity": 1, "concentration": 0, "pattern": 0, "total": 1}}}
        self.assertEqual(dr.level_text(res), "아비트라지 봇 (정황 강함) (활동 강도 1 + 호출 집중 0 + 거래 패턴 0 = 1, "
                                             "직접 근거: 한 거래 안 같은 토큰 순증가 8건, 태그 없음)")

    def test_group_change_from_prev_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "prev.md"
            p.write_text(f"| 구분 | 주소 |\n| --- | --- |\n| 판정 없음 | `{A[:6]}…{A[-4:]}` | 규칙: 사람 행동에 가까움 |\n")
            prev = dr.prev_groups(p)
        self.assertEqual(prev, {(A[:6], A[-4:]): "판정 없음"})
        body = dr.render(self.items, prev, mask=True)
        self.assertIn("- 그룹: 처음 보낸 판정: 판정 없음 → 현재 기준: 판정 나옴", body)
        self.assertIn("- 그룹: 판정 나옴", dr.render(self.items, {(A[:6], A[-4:]): "판정 나옴"}, mask=True))


if __name__ == "__main__":
    unittest.main()
