"""review_eval: 합성 라벨로 층별 분포·정밀도·hold 비교·kappa, 라벨 0건, unclear 처리, CSV 왕복."""
import json
import tempfile
import unittest
from pathlib import Path

import review_eval as rv
import review_labels as rl

H = lambda i: "0x%064x" % i


def make_key():
    """validated 10, not_arbitrage 6, hold_top 8, hold_random 8 (해시 번호 = 순서)."""
    key, i = [], 0
    for layer, n in (("validated", 10), ("not_arbitrage", 6), ("hold_top", 8), ("hold_random", 8)):
        for _ in range(n):
            i += 1
            key.append(dict(n=f"R{i:02d}", id=f"RV{i:03d}", tx_hash=H(i), layer=layer, verifier="x", sender="0xa", model_rank=None, model_score=None))
    return key


def rec(i, label, labeler="가", at="2026-11-20T00:00:00Z", line=None):
    return dict(id=f"RV{i:03d}", tx_hash=H(i), label=label, liquidation=0, flash_loan=0, note="n" if label == "unclear" else "",
                labeler=labeler, guide_version=rl.GUIDE_VERSION, reviewed_at=at, record_id="", channel="server", line=line or i)


class ClopperPearsonTest(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(rv.clopper_pearson(59, 59), (0.9505, 1.0))  # 0.05 ** (1/59) 의 보수
        self.assertEqual(rv.clopper_pearson(57, 59)[0], 0.8971)
        self.assertEqual(rv.clopper_pearson(0, 29), (0.0, 0.0981))  # 1 - 0.05 ** (1/29)
        self.assertEqual(rv.clopper_pearson(0, 0), (None, None))


class FisherTest(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(rv.fisher_exact(8, 2, 1, 5), 0.0350)   # 표준 예: p = 0.03497
        self.assertEqual(rv.fisher_exact(3, 3, 3, 3), 1.0)
        self.assertEqual(rv.fisher_exact(5, 0, 0, 5), round(2 / 252, 4))
        self.assertIsNone(rv.fisher_exact(0, 0, 0, 0))


class EvaluateTest(unittest.TestCase):
    def test_no_labels_is_waiting_without_error(self):
        res = rv.evaluate([], make_key())
        self.assertEqual(res["status"], rv.WAITING)
        self.assertEqual(res["layers"]["validated"]["unreviewed"], 10)
        self.assertEqual(rv.summary(res)[0].split(":")[0], rv.WAITING)
        res = rv.evaluate([rec(999, "arbitrage")], make_key())  # 키 밖 거래뿐이어도 대기
        self.assertEqual((res["status"], res["records_not_in_key"]), (rv.WAITING, 1))

    def test_layer_metrics(self):
        recs = ([rec(i, "arbitrage") for i in range(1, 9)] + [rec(9, "not_arbitrage"), rec(10, "unclear")]  # validated: 8 arb, 1 not, 1 unclear
                + [rec(11, "arbitrage"), rec(12, "not_arbitrage")]                                           # not_arbitrage: 1 arb of 2 reviewed, 4 unreviewed
                + [rec(i, "arbitrage") for i in range(17, 21)] + [rec(i, "not_arbitrage") for i in range(21, 24)] + [rec(24, "liquidation")]  # hold_top 4/8
                + [rec(25, "arbitrage")] + [rec(i, "not_arbitrage") for i in range(26, 32)] + [rec(32, "unclear")])                            # hold_random 1/7 (+1 unclear)
        res = rv.evaluate(recs, make_key())
        v = res["layers"]["validated"]
        self.assertEqual((v["reviewed"], v["unreviewed"], v["unclear"], v["decided"]), (10, 0, 1, 9))
        self.assertEqual(v["labels"], dict(arbitrage=8, not_arbitrage=1, liquidation=0, lp_redemption=0, unclear=1))
        p = res["validated_precision"]
        self.assertEqual((p["k"], p["n"], p["value"]), (8, 9, round(8 / 9, 4)))
        self.assertEqual(p["ci"], rv.ev.wilson(8, 9))
        self.assertEqual([(m["n"], m["human"]) for m in p["mismatches"]], [("R09", "not_arbitrage")])  # unclear 는 어긋난 건에 넣지 않는다
        self.assertEqual(res["layers"]["not_arbitrage"]["unreviewed"], 4)
        self.assertEqual(res["not_arbitrage_missed"]["count"], 1)
        self.assertEqual([m["n"] for m in res["not_arbitrage_missed"]["items"]], ["R11"])
        self.assertEqual(p["lower95_one_sided"], 0.5709)  # 8/9 의 Clopper-Pearson 한쪽 95% 하한 (scipy beta.ppf(0.05, 8, 2))
        na = res["layers"]["not_arbitrage"]["human_arbitrage"]
        self.assertEqual(res["not_arbitrage_missed"]["upper95_one_sided"], rv.clopper_pearson(na["k"], na["n"])[1])
        h = res["hold_top_vs_random"]
        self.assertEqual((h["hold_top"]["k"], h["hold_top"]["n"]), (4, 8))
        self.assertEqual((h["hold_random"]["k"], h["hold_random"]["n"]), (1, 7))   # unclear 는 분모 밖
        self.assertEqual(h["fisher_p"], rv.fisher_exact(4, 4, 1, 6))
        self.assertEqual(h["top_minus_random"], round(0.5 - 1 / 7, 4))
        self.assertEqual(res["agreement"], {"reviewers": 1, "note": "검토자 1명"})
        self.assertIn("검토자 1명", "\n".join(rv.summary(res)))
        self.assertNotIn(H(9), json.dumps(res))  # 어긋난 건은 해시를 줄여서 싣는다

    def test_two_reviewers_overlap_agreement_kappa_and_conflicts(self):
        recs = [rec(1, "arbitrage", "가"), rec(1, "arbitrage", "나"), rec(2, "arbitrage", "가"), rec(2, "not_arbitrage", "나"),
                rec(3, "not_arbitrage", "가"), rec(3, "not_arbitrage", "나"), rec(4, "arbitrage", "가"), rec(5, "arbitrage", "나")]
        res = rv.evaluate(recs, make_key())
        pair = res["agreement"]["pairs"][0]
        self.assertEqual((res["agreement"]["reviewers"], pair["overlap"], pair["agree"]), (2, 3, 2))
        self.assertEqual(pair["kappa"], rv.ev.kappa([("arbitrage", "arbitrage"), ("arbitrage", "not_arbitrage"), ("not_arbitrage", "not_arbitrage")]))
        self.assertEqual(res["conflicts"], 1)  # 2번 거래: 검토자끼리 다름 -> 비율에 넣지 않는다
        v = res["layers"]["validated"]
        self.assertEqual((v["reviewed"], v["conflicts"], v["unreviewed"], v["labels"]["arbitrage"]), (4, 1, 5, 3))

    def test_later_record_of_same_reviewer_wins(self):
        recs = [rec(1, "arbitrage", at="2026-11-20T00:00:00Z"), rec(1, "not_arbitrage", at="2026-11-21T00:00:00Z", line=99)]
        res = rv.evaluate(recs, make_key())
        self.assertEqual(res["layers"]["validated"]["labels"]["not_arbitrage"], 1)
        self.assertEqual(res["layers"]["validated"]["labels"]["arbitrage"], 0)

    def test_other_guide_version_is_not_mixed_and_caution_is_shown(self):
        # label-guide-v1(블라인드) 기록은 v2(제안을 본 검토) 기록과 섞어 세지 않는다
        old = [dict(rec(i, "not_arbitrage"), guide_version="label-guide-v1") for i in range(1, 6)]
        res = rv.evaluate(old + [rec(i, "arbitrage") for i in range(1, 3)], make_key())
        self.assertEqual((res["records"], res["records_other_guide"], res["guide_version"]), (2, 5, rl.GUIDE_VERSION))
        self.assertEqual(res["layers"]["validated"]["labels"]["arbitrage"], 2)
        self.assertEqual(res["layers"]["validated"]["labels"]["not_arbitrage"], 0)
        self.assertIn("독립 판정이 아니다", res["caution"])
        self.assertIn("label-guide-v2", res["caution"])
        self.assertTrue(rv.summary(res)[-1].startswith("주의:"))
        waiting = rv.evaluate(old, make_key())  # v1 기록뿐이면 검토 대기
        self.assertEqual((waiting["status"], waiting["records_other_guide"]), (rv.WAITING, 5))
        self.assertIn("독립 판정이 아니다", "\n".join(rv.summary(waiting)))
        with tempfile.TemporaryDirectory() as t:  # CSV 로 들어온 v1 행은 read_csv 가 버린 행으로 돌려준다
            p = Path(t) / "labels.csv"
            p.write_text(rl.to_csv(old + [rec(7, "arbitrage")]), encoding="utf-8")
            records, rejected = rl.read_csv(p)
            self.assertEqual((len(records), len(rejected)), (1, 5))

    def test_empty_denominator_gives_no_ratio_or_p(self):
        res = rv.evaluate([rec(1, "unclear")], make_key())
        self.assertEqual(res["status"], "채점됨")
        self.assertIsNone(res["validated_precision"]["value"])
        self.assertIsNone(res["hold_top_vs_random"]["fisher_p"])
        self.assertTrue(rv.summary(res))

    def test_csv_roundtrip_and_cli(self):
        key = make_key()
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "key.json").write_text(json.dumps(key))
            body = [dict(id=f"RV{i:03d}", tx_hash=H(i), label="arbitrage" if i % 2 else "not_arbitrage", liquidation=0, flash_loan=0,
                         note="", labeler="가", guide_version=rl.GUIDE_VERSION, reviewed_at="2026-11-20T00:00:00Z", record_id="", channel="browser")
                    for i in range(1, 13)]
            (t / "labels.csv").write_text(rl.to_csv(body), encoding="utf-8")
            records, rejected = rl.read_csv(t / "labels.csv")
            self.assertEqual((len(records), rejected), (12, []))
            res = rv.evaluate(records, json.loads((t / "key.json").read_text()))
            self.assertEqual(res["transactions_reviewed"], 12)
            self.assertEqual(res["validated_precision"]["k"], 5)


if __name__ == "__main__":
    unittest.main()
