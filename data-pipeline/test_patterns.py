"""patterns.py 오프라인 테스트: 지표 계산, 흐름 모양, 경로 재사용, robust z 와 이상 점수."""
import json
import math
import unittest

import operator_graph as og
import patterns as pt

A, B, C, D = "0x" + "a1" * 20, "0x" + "b2" * 20, "0x" + "c3" * 20, "0x" + "d4" * 20
TOKEN = "0x" + "70" * 20


def tr(h, sender, to, ts, category="external", value="0x1", asset=None):
    return {"hash": h, "blockNum": "0x1", "uniqueId": f"{h}:{sender}:{to}:{category}", "from": sender, "to": to,
            "category": category, "rawContract": {"value": value, "address": asset}, "metadata": {"blockTimestamp": ts}}


def ep(h, block, markets, status="hold"):
    return dict(tx_hash=h, block_number=block, tx_index=0, status=status,
                swaps=[dict(market=m, log_index=i) for i, m in enumerate(markets)], vault_swaps=[])


class MetricTest(unittest.TestCase):
    def test_hhi_and_evenness(self):
        self.assertEqual(pt.hhi({"x": 1}), 1.0)
        self.assertEqual(pt.hhi({"x": 1, "y": 1}), 0.5)
        self.assertIsNone(pt.hhi({}))
        self.assertEqual(pt.entropy_evenness([1] * 24), 1.0)
        self.assertEqual(pt.entropy_evenness([5] + [0] * 23), 0.0)
        self.assertIsNone(pt.entropy_evenness([0] * 24))

    def test_path_reuse(self):
        eps = [ep("0x3", 3, ["p1", "p2"]), ep("0x1", 1, ["p1", "p2"]), ep("0x2", 2, ["p2", "p1"]), ep("0x4", 4, [])]
        s = pt.path_stats(eps)
        self.assertEqual((s["episodes"], s["with_path"], s["distinct"]), (4, 3, 2))
        self.assertEqual(s["reuse"], round(1 - 2 / 3, 4))          # 3개 중 1개가 앞 경로를 다시 씀
        self.assertEqual((s["top_path"], s["top_count"]), (["p1", "p2"], 2))  # 순서가 다르면 다른 경로
        self.assertIsNone(pt.path_stats([ep("0x9", 1, [])])["reuse"])

    def test_episodes_deduped_across_results(self):
        # 대조군 주소는 random300_v2 와 controls_v2 에 같은 거래가 두 번 있다. 두 번 세면 경로 재사용이 0 -> 0.5 로 부푼다
        a = [dict(ep("0x1", 1, ["p1"]), eoa=A), dict(ep("0x2", 2, ["p2"]), eoa=A)]
        b = [dict(e, eoa=A.upper().replace("0X", "0x"), target_group="controls") for e in a] + [dict(ep("0x1", 1, ["p1"]), eoa=B)]
        u = list(og.unique_episodes([a, b]))
        self.assertEqual([(e["eoa"].lower(), e["tx_hash"]) for e in u], [(A, "0x1"), (A, "0x2"), (B, "0x1")])
        self.assertIs(u[0], a[0])                                    # 먼저 나온 결과(random300_v2)를 쓴다
        s = pt.path_stats([e for e in u if e["eoa"].lower() == A])
        self.assertEqual((s["episodes"], s["with_path"], s["reuse"]), (2, 2, 0.0))

    def test_flow_shape(self):
        self.assertEqual(pt.flow_shape(3, 2, 0.9, 10), "sink")
        self.assertEqual(pt.flow_shape(3, 2, 0.9, 4), "mixed")        # 송신 이동이 적으면 sink 아님
        self.assertEqual(pt.flow_shape(50, 2, 0.5, 10), "collect")
        self.assertEqual(pt.flow_shape(2, 50, 0.1, 100), "distribute")
        self.assertEqual(pt.flow_shape(20, 10, 0.2, 30), "mixed")

    def test_features_use_common_window(self):
        out = [tr("0x01", A, C, "2026-10-10T00:00:00.000Z", value="0x0"),   # 공통 구간 밖 (잘린 수신 경계 이전)
               tr("0x02", A, C, "2026-10-20T00:00:00.000Z", value="0x0"),
               tr("0x03", A, C, "2026-10-20T01:00:00.000Z", value="0x0"),
               tr("0x04", A, B, "2026-10-21T00:00:00.000Z", value="0x5")]
        inn = [tr("0x05", D, A, "2026-10-15T00:00:00.000Z", category="erc20", value="0x9", asset=TOKEN),
               tr("0x06", D, A, "2026-10-21T00:00:00.000Z", value="0x2")]
        r = pt.features(A, {"out": out, "in": inn, "truncated": {"out": False, "in": True}},
                        [ep("0x02", 1, ["p1"], "arbitrage_validated"), ep("0x03", 2, ["p1"])])
        f = r["features"]
        self.assertEqual(r["common_start"], "2026-10-15T00:00:00.000Z")
        self.assertEqual(r["out_tx"], 3)                                   # 10일 거래는 뺌, 15일 경계도 엄격히 뺌
        self.assertEqual(r["span_days"], 1.0)
        self.assertEqual(f["out_per_day"], 3.0)
        self.assertEqual(f["gap_median_s"], (3600 + 23 * 3600) / 2)
        self.assertEqual(f["call_top_share"], round(2 / 3, 4))
        self.assertEqual((f["fan_out"], f["fan_in"], f["out_hhi"], f["in_hhi"]), (1, 1, 1.0, 1.0))
        self.assertEqual(f["zero_value_share"], round(2 / 3, 4))
        self.assertEqual(f["token_kinds"], 0)                             # 토큰 수신은 경계에 걸려 빠짐
        self.assertEqual(f["path_reuse"], 0.5)
        self.assertEqual(r["path"]["status"], {"arbitrage_validated": 1, "hold": 1})


class AnomalyTest(unittest.TestCase):
    def test_robust_z_fallbacks(self):
        self.assertAlmostEqual(pt.robust_z(3.0, dict(median=1.0, mad=1.0, meanad=1.0)), round(2 / 1.4826, 3))
        self.assertAlmostEqual(pt.robust_z(3.0, dict(median=1.0, mad=0.0, meanad=0.5)), round(2 / (1.2533 * 0.5), 3))
        self.assertAlmostEqual(pt.robust_z(3.0, dict(median=1.0, mad=0.01, meanad=1.0)), round(2 / 1.2533, 3))  # 몰린 지표는 큰 쪽
        self.assertEqual(pt.robust_z(1.0, dict(median=1.0, mad=0.0, meanad=0.0)), 0.0)
        self.assertEqual(pt.robust_z(2.0, dict(median=1.0, mad=0.0, meanad=0.0)), pt.CAP)
        self.assertEqual(pt.robust_z(-1e9, dict(median=1.0, mad=1.0, meanad=1.0)), -pt.CAP)
        self.assertIsNone(pt.robust_z(None, dict(median=1.0, mad=1.0, meanad=1.0)))

    def test_transform(self):
        self.assertEqual(pt.transform("fan_out", 9), 1.0)
        self.assertEqual(pt.transform("out_hhi", 0.3), 0.3)
        self.assertIsNone(pt.transform("path_reuse", None))

    def rows(self):
        base = []
        for i in range(20):
            f = {n: 0.5 + (i % 5) * 0.01 for n in pt.FEATURE_NAMES}
            f["path_reuse"] = None if i % 2 else 0.5
            base.append(dict(address=f"0x{i:040x}", features=f, flow=dict(shape="mixed")))
        odd = dict(address="0x" + "ff" * 20, features={n: 0.5 for n in pt.FEATURE_NAMES}, flow=dict(shape="sink"))
        odd["features"].update(out_hhi=1.0, fan_out=500, hour_evenness=0.0)
        return {"random300": base, "known_arb5": [odd]}

    def test_score_reasons_and_percentile(self):
        rows = self.rows()
        ref = pt.analyse(rows)
        self.assertEqual(ref["path_reuse"]["n"], 10)                     # 값 없는 지표는 기준에서 빠짐
        odd = rows["known_arb5"][0]
        self.assertEqual({n for n, _ in odd["reasons"]}, {"out_hhi", "fan_out", "hour_evenness"})
        self.assertEqual(odd["score"], pt.CAP)                           # 세 지표 모두 상한
        self.assertTrue(odd["flagged"])
        self.assertEqual(odd["percentile"], 1.0)
        self.assertNotIn("rank", odd)                                    # 기준 밖 주소는 순위 없음
        ranks = sorted(r["rank"] for r in rows["random300"])
        self.assertEqual(ranks, list(range(1, 21)))
        z_odd = odd["z"]["hour_evenness"]
        self.assertLess(z_odd, 0)                                       # 낮은 쪽으로 드묾
        s = pt.summary(rows, ref)
        self.assertEqual(s["known_arb5"]["flagged"], 1)
        self.assertEqual(s["random300"]["with_path"], 10)

    def test_public_export_masks_non_random(self):
        rows = self.rows()
        ref = pt.analyse(rows)
        for name, rs in rows.items():
            for r in rs:
                r.update(group=name, span_days=1.0, out_tx=1, window=["2026-10-01T00:00:01.000Z", "2026-10-02T00:00:01.000Z"], top_call=A,
                         flow=dict(shape="mixed", out_moves=1, in_moves=1, out_top=B, out_top_share=1.0, in_top=None, in_top_share=None),
                         path=dict(episodes=0, with_path=0, distinct=0, reuse=None, top_path=["0x" + "ee" * 20], top_share=None, status={}))
        private = {rows["known_arb5"][0]["address"], B}
        pub = pt.public_export(rows, ref, pt.summary(rows, ref), private, {})
        text = json.dumps(pub, ensure_ascii=False)
        self.assertNotIn("ff" * 20, text)
        self.assertNotIn("b2" * 20, text)                                # 300개의 상대라도 비공개면 가림
        self.assertEqual(pub["others"][0]["id"], og.mask("0x" + "ff" * 20))
        self.assertNotIn("top_path", pub["others"][0]["path"])           # 비공개 주소는 경로 없음
        self.assertIsNone(pub["others"][0]["window"])                    # 가린 주소 행은 관측 구간 시각 없음 (블록 복원 방지)
        self.assertTrue(all(r["window"] for r in pub["addresses"].values()))  # 300개 주소는 그대로
        self.assertEqual(len(pub["addresses"]), 20)
        self.assertEqual(len(pub["top"]), 15)
        self.assertTrue(math.isclose(sum(1 for f in pub["features"]), len(pt.FEATURES)))


if __name__ == "__main__":
    unittest.main()
