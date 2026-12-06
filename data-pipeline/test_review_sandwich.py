"""검토 화면 샌드위치 묶음 자료(review_sandwich.py, mockup-data/review_sandwich.json)와 아비트라지 검토 자료 불변.

- entry: 블록 안 순서(앞 → 피해자 → 뒤), 비공개 주소 가리기, Base 만 조각 번호(거래 순번으로 맞춤), 참고 손익 원시 단위
- 제안(상태·근거·사유)은 후보 파일(v3 제안)이 아니라 실행 결과(v4)에서 읽는다
- 레포의 review_sandwich.json: 91건(이더리움 53, Base 38), 번호·id, 정렬, 상태·근거 8개(sandwich-v4), 기준 판
- radius-data 가 있으면: 다시 만들면 바이트가 같고, 비공개 주소가 그대로 나오지 않는다
- 아비트라지 review_items.json·review_suggestions.json 은 이 작업 전과 바이트가 같다 (116건 목록·id 그대로)
"""
import hashlib
import json
import re
import unittest
from pathlib import Path

import review_labels as rl
import review_sandwich as rs

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "mockup-data" / "review_sandwich.json"
DATA = next((d / "radius-data" for d in ROOT.parents if (d / "radius-data" / rs.CANDIDATES).is_file()), None)
GATES = ("closed_round_trip", "victim_same_direction", "attacker_identity", "victim_distinct", "swap_decoding",
         "same_token_gain", "profit_after_gas", "ordering_feasible")
A, B, BOT, PRIV, POOL = "0x" + "a1" * 20, "0x" + "b2" * 20, "0x" + "c3" * 20, "0x" + "d4" * 20, "0x" + "e5" * 20
X, Y = "0x" + "11" * 20, "0x" + "22" * 20


def leg(i, eoa, contract, t_in, t_out, a_in, a_out, log=1):
    return dict(tx="0x%064x" % i, tx_index=i, log_index=log, eoa=eoa, contract=contract, token_in=t_in, token_out=t_out,
                amount_in=a_in, amount_out=a_out)


def candidate(chain="base"):
    front, back = leg(10, A, BOT, X, Y, 100, 50), leg(14, A, BOT, Y, X, 50, 103)
    victims = [leg(11, PRIV, B, X, Y, 7, 3), leg(13, B, "", X, Y, 9, 4)]
    gates = {g: dict(status="met", detail="d " + g, evidence=[]) for g in GATES}
    # 후보 파일에는 v3 제안이 들어 있다. 화면은 실행 결과(v)의 제안을 쓴다
    old = dict(gates, closed_round_trip=dict(status="not_met", detail="v3"))
    c = dict(id=f"run:5:{front['log_index']}:{back['log_index']}", run="run", chain=chain, block=5, market=f"{POOL}:0xabc",
             kind="uniswap_v4", detected_by="eoa", closure="1.02", front=front, back=back, victims=victims,
             segments=dict(front=2, victims=[2, 3], back=4), block_segments=6, gates=old, suggestion="not_sandwich",
             reasons=["closed_round_trip:not_met"], profit=dict(gain_raw="3"))
    v = dict(victims=victims, between=dict(transactions=3, victim_transactions=2, other_transactions=1),
             money=dict(base_token=X, gas_wei="21", net_raw="2.5", payout_wei="0", net_after_payout_raw="1.5"),
             gates=gates, status="sandwich_validated", reasons=[])
    return c, v


class EntryTest(unittest.TestCase):
    def test_order_masking_and_flashblocks(self):
        c, v = candidate()
        it = rs.entry(c, v, lambda a: (a[:6] + "…" + a[-4:]) if a == PRIV else a)
        self.assertEqual([l["role"] for l in it["legs"]], ["front", "victim", "victim", "back"])
        self.assertEqual([l["tx_index"] for l in it["legs"]], [10, 11, 13, 14])
        self.assertEqual(it["legs"][1]["eoa"], PRIV[:6] + "…" + PRIV[-4:])      # 비공개 주소는 가린다
        self.assertIsNone(it["legs"][2]["contract"])                              # 빈 컨트랙트는 null
        self.assertEqual((it["market"], it["pool"]), (POOL, "0xabc"))             # V4: 주소와 풀 id 를 나눈다
        self.assertEqual(it["flashblocks"], dict(front=2, victims=[2, 3], back=4, block=6))
        self.assertEqual(it["between"], dict(transactions=3, victims=2, others=1))
        self.assertEqual([g["id"] for g in it["suggestion"]["gates"]], list(GATES))
        self.assertEqual((it["suggestion"]["status"], it["suggestion"]["reasons"]), ("sandwich_validated", []))   # v 의 제안
        self.assertEqual(it["suggestion"]["gates"][0], dict(id="closed_round_trip", status="met", detail="d closed_round_trip"))
        self.assertEqual(it["profit"], dict(token=X, gain_raw="3", gas_wei="21", net_raw="2", payout_wei="0", net_after_payout_raw="2",
                                            eth=None))

    def test_gain_priced_in_eth(self):
        """풀에 ETH 가 없어 시작 토큰을 ETH 로 환산한 건(규칙 token_gain_eth): wei 를 반올림한 정수와 환산 근거."""
        c, v = candidate("eth")
        v["money"] = dict(v["money"], net_raw=None, net_after_payout_raw=None)
        v["gain_eth"] = dict(wei_per_raw="4", basis="b", source={}, gain_wei="12", gas_wei="21", net_wei="-9.5",
                             payout_wei="0", net_after_payout_wei="-9.5")
        self.assertEqual(rs.entry(c, v, lambda a: a)["profit"]["eth"], dict(basis="b", net_wei="-10", net_after_payout_wei="-10"))
        v["gain_eth"] = dict(reason="no swap")      # 환산 못 함: null
        self.assertIsNone(rs.entry(c, v, lambda a: a)["profit"]["eth"])

    def test_ethereum_has_no_flashblocks_and_missing_money(self):
        c, v = candidate("eth")
        v["money"] = None
        it = rs.entry(c, v, lambda a: a)
        self.assertIsNone(it["flashblocks"])
        self.assertEqual(it["profit"], dict(token=None, gain_raw="3", gas_wei=None, net_raw=None, payout_wei=None, net_after_payout_raw=None,
                                            eth=None))

    def test_victim_segments_follow_transaction_index(self):
        """실행 결과의 피해자 스왑 순서가 후보의 거래 순서와 달라도 거래 순번으로 맞춘다."""
        c, v = candidate()
        v["victims"] = list(reversed(c["victims"]))
        c["segments"]["victims"] = [3, 2]
        self.assertEqual(rs.entry(c, v, lambda a: a)["flashblocks"]["victims"], [2, 3])


class CommittedDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = json.loads(OUT.read_text(encoding="utf-8"))

    def test_shape_numbering_and_order(self):
        d, items = self.d, self.d["items"]
        self.assertEqual((d["version"], d["guide_version"], d["labels"]), (rs.VERSION, rl.SANDWICH_GUIDE_VERSION, list(rl.SANDWICH_LABELS)))
        self.assertEqual(d["verifier"], "sandwich-v4")
        self.assertEqual((d["n"], len(items), d["sampling"]["by_chain"]), (91, 91, {"eth": 53, "base": 38}))
        self.assertEqual([it["n"] for it in items], [f"S{i:02d}" for i in range(1, 92)])
        self.assertEqual([it["id"] for it in items], [f"SW{i:03d}" for i in range(1, 92)])
        self.assertTrue(all(rl.SANDWICH_ID.fullmatch(it["id"]) and rl.ITEM_ID.fullmatch(it["id"]) for it in items))
        self.assertEqual([it["chain"] for it in items], ["eth"] * 53 + ["base"] * 38)     # 이더리움 먼저, 그 안은 블록 순
        for ch in ("eth", "base"):
            blocks = [it["block"] for it in items if it["chain"] == ch]
            self.assertEqual(blocks, sorted(blocks))
        self.assertEqual(len({it["case"] for it in items}), 91)

    def test_legs_gates_and_statuses(self):
        for it in self.d["items"]:
            legs = it["legs"]
            self.assertEqual((legs[0]["role"], legs[-1]["role"]), ("front", "back"), it["n"])
            self.assertTrue(all(l["role"] == "victim" for l in legs[1:-1]) and len(legs) >= 3)
            self.assertEqual([l["tx_index"] for l in legs], sorted(l["tx_index"] for l in legs))   # 블록 안 순서
            self.assertTrue(all(re.fullmatch(r"0x[0-9a-f]{64}", l["tx"]) for l in legs))
            self.assertEqual(it["between"]["transactions"], legs[-1]["tx_index"] - legs[0]["tx_index"] - 1)
            self.assertEqual(it["between"]["victims"], len(legs) - 2)
            self.assertIn(it["suggestion"]["status"], self.d["statuses"])
            self.assertEqual([g["id"] for g in it["suggestion"]["gates"]], list(GATES))
            self.assertEqual(it["flashblocks"] is None, it["chain"] == "eth")
            if it["flashblocks"]:
                self.assertEqual(len(it["flashblocks"]["victims"]), len(legs) - 2)
        self.assertEqual(self.d["statuses"], ["sandwich_validated", "sandwich_unprofitable", "sandwich_profit_unknown", "hold",
                                              "not_sandwich"])
        st = [it["suggestion"]["status"] for it in self.d["items"]]
        self.assertEqual({s: st.count(s) for s in set(st)},
                         {"sandwich_validated": 24, "sandwich_unprofitable": 7, "sandwich_profit_unknown": 22, "hold": 36,
                          "not_sandwich": 2})

    def test_profit_unknown_and_hold(self):
        """손익 계산 못 함: 모양 근거 5개가 모두 충족이고 손익 쪽 근거만 판단 불가. 제안 없음(보류): 모양 근거가 판단 불가.
        이더리움에는 보류가 없다 (모양 근거는 모두 충족). Base 보류는 모두 순서 근거가 판단 불가다."""
        shape = ("closed_round_trip", "victim_same_direction", "attacker_identity", "victim_distinct", "ordering_feasible")
        for it in self.d["items"]:
            g = {x["id"]: x["status"] for x in it["suggestion"]["gates"]}
            if it["suggestion"]["status"] == "sandwich_profit_unknown":
                self.assertTrue(all(g[k] == "met" for k in shape), it["n"])
                self.assertTrue({k for k, v in g.items() if v != "met"} <= {"swap_decoding", "same_token_gain", "profit_after_gas"})
            if it["suggestion"]["status"] == "hold":
                self.assertEqual((it["chain"], g["ordering_feasible"]), ("base", "pending"), it["n"])
        self.assertFalse([it["n"] for it in self.d["items"] if it["chain"] == "eth" and it["suggestion"]["status"] == "hold"])
        # 풀에 WETH 가 없는 USDT 건은 기준 풀 가격으로 ETH 환산: S27·S46 통과, S07·S08·S29·S30 손해
        by_n = {it["n"]: it for it in self.d["items"]}
        self.assertEqual({n: by_n[n]["suggestion"]["status"] for n in ("S07", "S08", "S27", "S29", "S30", "S46")},
                         dict(S07="sandwich_unprofitable", S08="sandwich_unprofitable", S27="sandwich_validated",
                              S29="sandwich_unprofitable", S30="sandwich_unprofitable", S46="sandwich_validated"))
        for n in ("S07", "S08", "S27", "S29", "S30", "S46"):
            self.assertIn("WETH/USDT", by_n[n]["profit"]["eth"]["basis"], n)
        # 이더리움 USDC 는 기준 풀이 없어 그대로 (S51)
        self.assertIsNone(by_n["S51"]["profit"]["eth"])
        self.assertEqual(by_n["S51"]["suggestion"]["status"], "sandwich_profit_unknown")

    def test_closure_within_ten_percent_is_met(self):
        """sandwich-v4: 후보는 모두 되판 양 차이 10% 안이라 되팖 근거가 충족이다. 정확히(1e-4 안) 되판 것은 설명에만 적힌다."""
        from fractions import Fraction
        exact = 0
        for it in self.d["items"]:
            g = it["suggestion"]["gates"][0]
            off = abs(Fraction(it["closure"]) - 1)
            self.assertTrue(off <= Fraction(1, 10), it["n"])
            self.assertEqual(g["status"], "met", it["n"])
            self.assertEqual("exact round trip" in g["detail"], off <= Fraction(1, 10_000), it["n"])
            exact += off <= Fraction(1, 10_000)
        self.assertEqual(exact, 49)
        # 이더리움 S02(1.8%)·S43(2.1%)·S48(2.0%) 는 v3 에서 아님이었다. v4 에서 S02·S43 은 스왑 해석 확인만 판단 불가라
        # 손익 계산 못 함, S48 은 밖으로 나간 ETH 를 읽어(캐시 채움) 통과
        by_n = {it["n"]: it for it in self.d["items"]}
        self.assertEqual([by_n[n]["suggestion"]["status"] for n in ("S02", "S43", "S48", "S49")],
                         ["sandwich_profit_unknown", "sandwich_profit_unknown", "sandwich_validated", "sandwich_unprofitable"])

    @unittest.skipUnless(DATA, "radius-data 없음")
    def test_rebuild_is_identical_and_private_addresses_masked(self):
        import review_items as ri
        fresh = rs.build(DATA)
        self.assertEqual(json.dumps(fresh, ensure_ascii=False, indent=1) + "\n", OUT.read_text(encoding="utf-8"))
        public = {l.strip().lower() for l in (DATA / "random300" / "addresses.txt").read_text().splitlines() if l.strip()}
        private = ri.private_addresses(DATA) - public
        text = OUT.read_text(encoding="utf-8").lower()
        self.assertEqual([a for a in private if a in text], [])
        self.assertEqual(fresh["source"]["masked_private"], 1)   # 이더리움 후보 1건의 피해자 호출 컨트랙트


class ArbitrageUnchangedTest(unittest.TestCase):
    """샌드위치 묶음을 더해도 아비트라지 검토 자료(116건 목록·번호·id·제안)는 바이트 그대로다."""

    def test_files_and_visible_list(self):
        sha = lambda name: hashlib.sha256((ROOT / "mockup-data" / name).read_bytes()).hexdigest()
        self.assertEqual(sha("review_items.json"), "8636521f4e7fa69789686462914c98c9955311d8bd5441189ec5fdafa8e90b18")
        self.assertEqual(sha("review_suggestions.json"), "606aa1c2a9a16d84d7237f0eb236fded81d31602f02f42520531423fafc023e9")
        items = json.loads((ROOT / "mockup-data" / "review_items.json").read_text(encoding="utf-8"))["items"]
        self.assertEqual([it["id"] for it in items], [it["id"] for it in items if it["id"].startswith("RV")])
        self.assertEqual(len([it for it in items if not it.get("excluded")]), 116)
        self.assertEqual((rl.GUIDE_VERSION, rl.GUIDE_SHA256), ("label-guide-v2", "9e9ba4b5f02007888695d1e6589e397b4980b2cdd87c8978f93bf63e1c5ecd47"))


if __name__ == "__main__":
    unittest.main()
