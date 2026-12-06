"""검토 화면 샌드위치 묶음 자료(review_sandwich.py, mockup-data/review_sandwich.json)와 아비트라지 검토 자료 불변.

- entry: 블록 안 순서(앞 → 피해자 → 뒤), 비공개 주소 가리기, Base 만 조각 번호(거래 순번으로 맞춤), 참고 손익 원시 단위
- 제안(상태·근거·사유)은 후보 파일(v3 제안)이 아니라 실행 결과(v4)에서 읽는다
- 뒤 거래만 있는 건(backruns): 실행 후보와 겹치는 거래는 빼고 시드로 고른다, 화면 항목은 앞 거래 없이 피해자 → 뒤, 제안 아님
- 레포의 review_sandwich.json: 68건(이더리움 후보 53 + 뒤 거래만 있는 건 15, Base 없음), 번호·id, 블록 순으로 섞인 순서,
  상태·근거(sandwich-v4), 기준 판
- radius-data 가 있으면: 다시 만들면 바이트가 같고(시드 표본 포함), 실행 후보 전체와 거래가 겹치지 않고, 비공개 주소가 그대로 나오지 않는다
- 아비트라지 review_items.json·review_suggestions.json 은 이 작업 전과 바이트가 같다 (116건 목록·id 그대로)
"""
import hashlib
import json
import random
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


def backrun(block, t_idx, log=1):
    """sandwich.find_backruns 한 건: 피해자(target)와 바로 다음 거래(backrun), 토큰은 자리 표시."""
    t = dict(leg(t_idx, PRIV, B, "token0", "token1", 7, 3, log), tx="0x%032x%032x" % (block, t_idx), fee_wei="1", gas_price_wei="1")
    b = dict(leg(t_idx + 1, A, BOT, "token1", "token0", 3, 8, log + 5), tx="0x%032x%032x" % (block, t_idx + 1), fee_wei="1",
             gas_price_wei="1")
    return dict(block=block, market=f"{POOL}:0xabc", kind="uniswap_v4", target=t, backrun=b, cycle=False, cycle_markets=[])


class BackrunTest(unittest.TestCase):
    def test_entry_has_no_front_and_suggests_not_sandwich(self):
        b = backrun(7, 20)
        it = rs.backrun_entry(rs.backrun_key("run", b), "eth", b, {"token0": X, "token1": Y},
                              lambda a: (a[:6] + "…" + a[-4:]) if a == PRIV else a)
        self.assertEqual(it["case"], "run:7:backrun:1:6")
        self.assertEqual([l["role"] for l in it["legs"]], ["victim", "back"])
        self.assertEqual([l["tx_index"] for l in it["legs"]], [20, 21])
        self.assertEqual([(l["token_in"], l["token_out"]) for l in it["legs"]], [(X, Y), (Y, X)])   # 실제 토큰으로
        self.assertEqual(it["legs"][0]["eoa"], PRIV[:6] + "…" + PRIV[-4:])
        self.assertEqual((it["market"], it["pool"]), (POOL, "0xabc"))
        self.assertEqual((it["closure"], it["between"], it["flashblocks"], it["profit"], it["detected_by"]), (None,) * 5)
        sg = it["suggestion"]
        self.assertEqual((sg["status"], sg["reasons"]), ("not_sandwich", ["closed_round_trip:not_met"]))
        self.assertEqual([(g["id"], g["status"]) for g in sg["gates"]], [("closed_round_trip", "not_met")])
        self.assertIn("no front leg", sg["gates"][0]["detail"])

    def test_sample_excludes_overlap_and_is_seeded(self):
        """실행 후보 전체(표본에 안 든 후보 포함)의 거래와 겹치는 것은 빼고, 정렬한 뒤 시드로 고른다. 결과는 블록 순."""
        rows = [backrun(100 + i, 5, log=i) for i in range(30)]
        c, _ = candidate("eth")
        c["victims"] = [dict(c["victims"][0], tx=rows[3]["target"]["tx"])]      # 피해자로 겹침
        c2 = dict(c, front=dict(c["front"], tx=rows[8]["backrun"]["tx"]), victims=[])   # 앞 거래로 겹침
        r = dict(candidates=[c, c2], backruns=list(reversed(rows)))
        got, rec = rs.sample_backruns(r, run="run", seed=7, take=10)
        self.assertEqual(rec, dict(run="run", seed=7, available=30, overlapping=2, eligible=28, taken=10))
        self.assertFalse({rows[3]["target"]["tx"], rows[8]["backrun"]["tx"]} & {x["tx"] for b in got for x in (b["target"], b["backrun"])})
        eligible = [b for i, b in enumerate(rows) if i not in (3, 8)]
        self.assertEqual(got, sorted(random.Random(7).sample(eligible, 10), key=rs.backrun_order))
        self.assertEqual(got, rs.sample_backruns(r, run="run", seed=7, take=10)[0])        # 같은 시드면 같다
        self.assertNotEqual(got, rs.sample_backruns(r, run="run", seed=8, take=10)[0])

    def test_items_interleave_by_block(self):
        """화면 순서는 블록·첫 거래 순번 순: 뒤 거래만 있는 건이 후보 사이에 섞인다."""
        c, v = candidate("eth")
        early, late = backrun(4, 2), backrun(6, 2)
        rows = [rs.entry(c, v, lambda a: a)] + [rs.backrun_entry(rs.backrun_key("run", b), "eth", b, {"token0": X, "token1": Y}, lambda a: a)
                                                for b in (late, early)]
        self.assertEqual([it["block"] for it in sorted(rows, key=rs.item_order)], [4, 5, 6])


class CommittedDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = json.loads(OUT.read_text(encoding="utf-8"))
        cls.pos = [it for it in cls.d["items"] if ":backrun:" not in it["case"]]
        cls.neg = [it for it in cls.d["items"] if ":backrun:" in it["case"]]

    def test_shape_numbering_and_order(self):
        d, items = self.d, self.d["items"]
        self.assertEqual((d["version"], d["guide_version"], d["labels"]), (rs.VERSION, rl.SANDWICH_GUIDE_VERSION, list(rl.SANDWICH_LABELS)))
        self.assertEqual(d["verifier"], "sandwich-v4")
        self.assertEqual((d["n"], len(items), d["sampling"]["by_chain"]), (68, 68, {"eth": 68, "base": 0}))
        self.assertEqual([it["n"] for it in items], [f"S{i:02d}" for i in range(1, 69)])
        self.assertEqual([it["id"] for it in items], [f"SW{i:03d}" for i in range(1, 69)])
        self.assertTrue(all(rl.SANDWICH_ID.fullmatch(it["id"]) and rl.ITEM_ID.fullmatch(it["id"]) for it in items))
        self.assertEqual(items, sorted(items, key=rs.item_order))                        # 블록·첫 거래 순번 순
        self.assertEqual(len({it["case"] for it in items}), 68)
        self.assertTrue(all(re.fullmatch(r"eth_1h:\d+:(\d+:\d+|backrun:\d+:\d+)", it["case"]) for it in items))

    def test_no_base_items(self):
        """Base 후보는 싣지 않는다 (사람이 원문으로 순서를 확인할 수 없음). 조각 번호도 없다."""
        self.assertEqual({it["chain"] for it in self.d["items"]}, {"eth"})
        self.assertTrue(all(it["flashblocks"] is None for it in self.d["items"]))
        self.assertEqual(self.d["tokens"]["base"], {})
        self.assertFalse([w for w in ("base_1h", "random300_validated", "answer_set") if w in self.d["source"]["results"]])

    def test_composition_53_candidates_and_15_backruns(self):
        d = self.d
        self.assertEqual((len(self.pos), len(self.neg)), (53, 15))
        self.assertEqual((d["sampling"]["candidates"], d["sampling"]["backruns"]["taken"]), (53, 15))
        self.assertEqual({k: v for k, v in d["sampling"]["backruns"].items() if k != "rule"},
                         dict(run="eth_1h", seed=20261207, available=297, overlapping=18, eligible=279, taken=15))
        self.assertIn("20261207", d["sampling"]["rule"])
        self.assertIn("random.Random(20261207)", d["sampling"]["backruns"]["rule"])
        self.assertTrue(all(it["suggestion"]["status"] != "not_sandwich" for it in self.pos))      # 후보는 모두 판정기 양성
        self.assertTrue(all(it["suggestion"]["status"] == "not_sandwich" for it in self.neg))
        pos_tx = {l["tx"] for it in self.pos for l in it["legs"]}
        self.assertFalse(pos_tx & {l["tx"] for it in self.neg for l in it["legs"]})                # 거래가 겹치지 않는다

    def test_backruns_are_interleaved(self):
        """뒤 거래만 있는 건은 끝에 몰리지 않고 후보 사이에 섞인다."""
        idx = [i for i, it in enumerate(self.d["items"]) if ":backrun:" in it["case"]]
        self.assertLess(idx[0], 10)
        self.assertNotEqual(idx, list(range(53, 68)))
        self.assertGreater(max(idx), 53)

    def test_legs_gates_and_statuses(self):
        for it in self.d["items"]:
            legs = it["legs"]
            self.assertEqual([l["tx_index"] for l in legs], sorted(l["tx_index"] for l in legs))   # 블록 안 순서
            self.assertTrue(all(re.fullmatch(r"0x[0-9a-f]{64}", l["tx"]) for l in legs))
            self.assertIn(it["suggestion"]["status"], self.d["statuses"])
        for it in self.pos:
            legs = it["legs"]
            self.assertEqual((legs[0]["role"], legs[-1]["role"]), ("front", "back"), it["n"])
            self.assertTrue(all(l["role"] == "victim" for l in legs[1:-1]) and len(legs) >= 3)
            self.assertEqual(it["between"]["transactions"], legs[-1]["tx_index"] - legs[0]["tx_index"] - 1)
            self.assertEqual(it["between"]["victims"], len(legs) - 2)
            self.assertEqual([g["id"] for g in it["suggestion"]["gates"]], list(GATES))
        for it in self.neg:   # 앞 거래 없이 피해자 → 바로 다음 뒤 거래 (다른 쪽, 반대 방향), 실제 토큰
            v, b = it["legs"]
            self.assertEqual((v["role"], b["role"], b["tx_index"]), ("victim", "back", v["tx_index"] + 1), it["n"])
            self.assertEqual((b["token_in"], b["token_out"]), (v["token_out"], v["token_in"]), it["n"])
            self.assertNotEqual(v["eoa"], b["eoa"])
            self.assertTrue(all(re.fullmatch(r"0x[0-9a-f]{40}", a) for a in (v["token_in"], v["token_out"])), it["n"])
            self.assertEqual((it["closure"], it["between"], it["profit"]), (None, None, None))
            self.assertEqual([(g["id"], g["status"]) for g in it["suggestion"]["gates"]], [("closed_round_trip", "not_met")])
            self.assertEqual(it["suggestion"]["reasons"], ["closed_round_trip:not_met"])
        self.assertEqual(self.d["statuses"], ["sandwich_validated", "sandwich_unprofitable", "sandwich_profit_unknown", "hold",
                                              "not_sandwich"])
        st = [it["suggestion"]["status"] for it in self.d["items"]]
        self.assertEqual({s: st.count(s) for s in set(st)},
                         {"sandwich_validated": 24, "sandwich_unprofitable": 7, "sandwich_profit_unknown": 22, "not_sandwich": 15})

    def test_profit_unknown_and_hold(self):
        """손익 계산 못 함: 모양 근거 5개가 모두 충족이고 손익 쪽 근거만 판단 불가. 이더리움 후보에는 보류가 없다 (모양 근거는 모두 충족)."""
        shape = ("closed_round_trip", "victim_same_direction", "attacker_identity", "victim_distinct", "ordering_feasible")
        for it in self.d["items"]:
            g = {x["id"]: x["status"] for x in it["suggestion"]["gates"]}
            if it["suggestion"]["status"] == "sandwich_profit_unknown":
                self.assertTrue(all(g[k] == "met" for k in shape), it["n"])
                self.assertTrue({k for k, v in g.items() if v != "met"} <= {"swap_decoding", "same_token_gain", "profit_after_gas"})
        self.assertFalse([it["n"] for it in self.d["items"] if it["suggestion"]["status"] == "hold"])
        # 풀에 WETH 가 없는 USDT 건은 기준 풀 가격으로 ETH 환산: S37·S60 통과, S09·S10·S43·S44 손해 (번호는 뒤 거래만 있는 건을 섞은 뒤의 것)
        by_n = {it["n"]: it for it in self.d["items"]}
        self.assertEqual({n: by_n[n]["suggestion"]["status"] for n in ("S09", "S10", "S37", "S43", "S44", "S60")},
                         dict(S09="sandwich_unprofitable", S10="sandwich_unprofitable", S37="sandwich_validated",
                              S43="sandwich_unprofitable", S44="sandwich_unprofitable", S60="sandwich_validated"))
        for n in ("S09", "S10", "S37", "S43", "S44", "S60"):
            self.assertIn("WETH/USDT", by_n[n]["profit"]["eth"]["basis"], n)
        # 이더리움 USDC 는 기준 풀이 없어 그대로 (S65)
        self.assertIsNone(by_n["S65"]["profit"]["eth"])
        self.assertEqual(by_n["S65"]["suggestion"]["status"], "sandwich_profit_unknown")

    def test_closure_within_ten_percent_is_met(self):
        """sandwich-v4: 후보는 모두 되판 양 차이 10% 안이라 되팖 근거가 충족이다. 정확히(1e-4 안) 되판 것은 설명에만 적힌다."""
        from fractions import Fraction
        exact = 0
        for it in self.pos:
            g = it["suggestion"]["gates"][0]
            off = abs(Fraction(it["closure"]) - 1)
            self.assertTrue(off <= Fraction(1, 10), it["n"])
            self.assertEqual(g["status"], "met", it["n"])
            self.assertEqual("exact round trip" in g["detail"], off <= Fraction(1, 10_000), it["n"])
            exact += off <= Fraction(1, 10_000)
        self.assertEqual(exact, 43)
        # 이더리움 S02(1.8%)·S57(2.1%)·S62(2.0%) 는 v3 에서 아님이었다. v4 에서 S02·S57 은 스왑 해석 확인만 판단 불가라
        # 손익 계산 못 함, S62 는 밖으로 나간 ETH 를 읽어(캐시 채움) 통과
        by_n = {it["n"]: it for it in self.d["items"]}
        self.assertEqual([by_n[n]["suggestion"]["status"] for n in ("S02", "S57", "S62", "S63")],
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

    @unittest.skipUnless(DATA, "radius-data 없음")
    def test_backrun_sample_from_run_result(self):
        """실행 결과의 backruns 에서 시드 20261207 로 고른 15건이 레포의 뒤 거래만 있는 건과 같고, 실행 후보 전체(표본 밖 포함)와
        거래가 겹치지 않는다."""
        r = json.loads((DATA / rs.RESULTS / "eth_1h.json").read_text(encoding="utf-8"))
        used = {x["tx"] for c in r["candidates"] for x in (c["front"], c["back"], *c["victims"])}
        eligible = sorted((b for b in r["backruns"] if not {b["target"]["tx"], b["backrun"]["tx"]} & used), key=rs.backrun_order)
        want = sorted(random.Random(20261207).sample(eligible, 15), key=rs.backrun_order)
        neg = [it for it in self.d["items"] if ":backrun:" in it["case"]]
        self.assertEqual([it["case"] for it in neg], [rs.backrun_key("eth_1h", b) for b in want])
        self.assertEqual([[l["tx"] for l in it["legs"]] for it in neg], [[b["target"]["tx"], b["backrun"]["tx"]] for b in want])
        self.assertFalse(used & {l["tx"] for it in neg for l in it["legs"]})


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
