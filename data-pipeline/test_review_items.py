"""review_items: 층화 배분·고르기, 원문 해석(가짜 영수증), 토큰 정보, 가리기, 커밋된 mockup-data/review_items.json."""
import json
import pathlib
import re
import unittest
from collections import Counter

import direct_evidence as de
import review_items as ri
import review_labels as rl
from pipeline import TRANSFER, V2

ROOT = pathlib.Path(__file__).resolve().parent.parent
ITEMS = ROOT / "mockup-data" / "review_items.json"
A, B, C, POOL, POOL2, BOT = ("0x" + c * 40 for c in "abcdef")
TOK1, TOK2 = "0x" + "1" * 40, "0x" + "2" * 40
TX = "0x" + "9" * 64


def find_data():
    for base in (ROOT, *ROOT.parents):
        if (base / "radius-data" / "review" / "cache" / "responses").is_dir():
            return base / "radius-data"
    return None


def word(v):
    return "%064x" % (v % 2**256)


def topic_addr(a):
    return "0x" + "0" * 24 + a[2:]


class FakeSource:
    """메서드·인자 -> 결과. 없는 요청은 오류 응답(RPCError)."""
    def __init__(self, answers):
        self.answers, self.seen, self.requests = answers, [], 0

    def call(self, method, params):
        self.seen.append((method, json.dumps(params, sort_keys=True)))
        key = (method, json.dumps(params, sort_keys=True))
        if key not in self.answers:
            raise de.RPCError(method, {"code": -32000, "message": "execution reverted"})
        return self.answers[key]


def k(method, params):
    return (method, json.dumps(params, sort_keys=True))


def receipt():
    """A 가 BOT 컨트랙트를 불러 TOK1 -> (POOL) TOK2 -> (POOL2) TOK1 로 돌아오는 가짜 거래."""
    log = lambda i, addr, topics, data: dict(logIndex=hex(i), address=addr, topics=topics, data=data)
    tr = lambda i, tok, f, t, v: log(i, tok, [TRANSFER, topic_addr(f), topic_addr(t)], "0x" + word(v))
    # V2 Swap(sender, amount0In, amount1In, amount0Out, amount1Out, to): POOL token0=TOK1 token1=TOK2
    sw = lambda i, pool, a0i, a1i, a0o, a1o: log(i, pool, [V2, topic_addr(BOT), topic_addr(BOT)],
                                                  "0x" + word(a0i) + word(a1i) + word(a0o) + word(a1o))
    logs = [tr(1, TOK1, BOT, POOL, 1000), tr(2, TOK2, POOL, BOT, 50), sw(3, POOL, 1000, 0, 0, 50),
            tr(4, TOK2, BOT, POOL2, 50), tr(5, TOK1, POOL2, BOT, 1100), sw(6, POOL2, 0, 50, 1100, 0)]
    return dict(blockNumber=hex(100), transactionIndex="0x3", status="0x1", gasUsed=hex(21000), effectiveGasPrice=hex(10),
                l1Fee=hex(5), **{"from": A, "to": BOT}, logs=logs)


def answers():
    sym = lambda s: "0x" + word(32) + word(len(s)) + s.encode().hex().ljust(64, "0")
    out = {k("eth_getTransactionReceipt", [TX]): receipt(),
           k("eth_getBlockByNumber", [hex(100), True]): dict(timestamp=hex(1_761_600_000), transactions=[
               {"hash": TX, "value": hex(7), "input": "0xdeadbeef0000"}]),
           k("eth_call", [dict(to=TOK1, data=ri.SYMBOL), hex(ri.TO_BLOCK)]): sym("ONE"),
           k("eth_call", [dict(to=TOK1, data=ri.DECIMALS), hex(ri.TO_BLOCK)]): "0x" + word(6)}
    for pool in (POOL, POOL2):
        out[k("eth_call", [dict(to=pool, data=de.TOKEN0), hex(ri.TO_BLOCK)])] = "0x" + word(int(TOK1, 16))
        out[k("eth_call", [dict(to=pool, data=de.TOKEN1), hex(ri.TO_BLOCK)])] = "0x" + word(int(TOK2, 16))
    return out


class PureTest(unittest.TestCase):
    def test_quotas_largest_remainder(self):
        self.assertEqual(ri.quotas({"arbitrage": 71, "not_arbitrage": 97, "other": 16}, 30),
                         {"arbitrage": 11, "not_arbitrage": 16, "other": 3})
        self.assertEqual(ri.quotas({"arbitrage": 1, "not_arbitrage": 1, "other": 1}, 2), {"arbitrage": 1, "not_arbitrage": 1, "other": 0})
        self.assertEqual(sum(ri.quotas({"arbitrage": 5, "not_arbitrage": 0, "other": 2}, 7).values()), 7)

    def test_choose_is_seeded_proportional_and_ignores_the_verifier(self):
        rows = [dict(tx_hash="0x%064x" % i, label=l, status=s) for i, (l, s) in enumerate(
            [("arbitrage", "arbitrage_validated")] * 20 + [("not_arbitrage", "hold")] * 25 + [("lp_redemption", "hold")] * 4 + [("unclear", "hold")])]
        a, strata = ri.choose(rows, 10, seed=1)
        b, _ = ri.choose([dict(r, status="not_arbitrage") for r in reversed(rows)], 10, seed=1)
        self.assertEqual([r["tx_hash"] for r in a], [r["tx_hash"] for r in b])  # 입력 순서·검증기 상태와 무관
        self.assertEqual(Counter(ri.group_of(r["label"]) for r in a), Counter(arbitrage=4, not_arbitrage=5, other=1))
        self.assertEqual(strata["other"], dict(pool=5, picked=1))
        self.assertNotEqual([r["tx_hash"] for r in a], [r["tx_hash"] for r in ri.choose(rows, 10, seed=2)[0]])

    def test_abi_string(self):
        self.assertEqual(ri.abi_string("0x" + word(32) + word(4) + b"USDC".hex().ljust(64, "0")), "USDC")
        self.assertEqual(ri.abi_string("0x" + b"MKR".hex().ljust(64, "0")), "MKR")  # bytes32
        self.assertIsNone(ri.abi_string("0x"))
        self.assertIsNone(ri.abi_string("0x" + word(32) + word(2) + "0a0d".ljust(64, "0")))  # 제어 문자

    def test_item_decodes_without_judging(self):
        src = FakeSource(answers())
        it, tokens, seen = ri.item(de.Verifier(src, ri.TO_BLOCK), TX, private={BOT})
        self.assertEqual((it["status"], it["block"], it["tx_index"], it["time"]), (1, 100, 3, "2025-10-27T21:20:00Z"))
        self.assertEqual((it["sender"], it["to"], it["value_wei"], it["method"]), (A, BOT[:6] + "…" + BOT[-4:], "7", "0xdeadbeef"))
        self.assertEqual(it["gas"], dict(l2_wei="210000", l1_wei="5", total_wei="210005"))
        self.assertEqual([t["i"] for t in it["transfers"]], [1, 2, 4, 5])
        self.assertEqual([(s["i"], s["token_in"], s["raw_in"], s["token_out"], s["raw_out"]) for s in it["swaps"]],
                         [(3, TOK1, "1000", TOK2, "50"), (6, TOK2, "50", TOK1, "1100")])
        self.assertEqual(it["sender_net"], [dict(token=TOK1, raw="100")])  # BOT(호출 컨트랙트)의 순변화
        self.assertEqual(tokens, {TOK1, TOK2})
        self.assertTrue({A, BOT, POOL, POOL2} <= seen)
        self.assertNotIn(BOT, json.dumps(it))           # 비공개 주소는 가려 적는다
        self.assertNotIn("reveal", it)                   # 검증기 결과는 build 가 따로 붙인다
        self.assertFalse(any("status" in s or "cycle" in s for s in it["swaps"]))
        self.assertEqual(ri.token_meta(src, TOK1), {"symbol": "ONE", "decimals": 6})
        self.assertEqual(ri.token_meta(src, TOK2), {"symbol": None, "decimals": None})  # 읽지 못하면 원시 단위
        self.assertEqual(ri.token_meta(src, de.ZERO), {"symbol": "ETH", "decimals": 18})

    def test_failed_transaction_has_no_swaps(self):
        a = answers()
        r = receipt()
        r["status"] = "0x0"
        a[k("eth_getTransactionReceipt", [TX])] = r
        it, _, _ = ri.item(de.Verifier(FakeSource(a), ri.TO_BLOCK), TX)
        self.assertEqual((it["status"], it["swaps"]), (0, []))


class ItemsFileTest(unittest.TestCase):
    def setUp(self):
        self.text = ITEMS.read_text(encoding="utf-8")
        self.d = json.loads(self.text)

    def test_shape_and_sampling(self):
        d = self.d
        self.assertEqual((d["version"], d["n"], len(d["items"]), d["seed"]), (ri.VERSION, 30, 30, ri.SEED))
        self.assertEqual((d["columns"], d["labels"], d["guide_version"]), (list(rl.COLUMNS), list(rl.LABELS), rl.GUIDE_VERSION))
        self.assertEqual(d["sampling"]["strata"], {"arbitrage": {"pool": 71, "picked": 11},
                                                   "not_arbitrage": {"pool": 97, "picked": 16}, "other": {"pool": 16, "picked": 3}})
        self.assertEqual(d["sampling"]["adjudicated"], 4)
        self.assertEqual(Counter(ri.group_of(i["reveal"]["preliminary"]) for i in d["items"]), Counter(arbitrage=11, not_arbitrage=16, other=3))
        self.assertEqual([i["n"] for i in d["items"]], [f"R{j:02d}" for j in range(1, 31)])
        self.assertEqual(len({i["tx"] for i in d["items"]}), 30)
        for i in d["items"]:
            self.assertRegex(i["tx"], r"^0x[0-9a-f]{64}$")
            self.assertRegex(i["id"], r"^AS\d{3}$")
            self.assertIn(i["reveal"]["verifier"], ("arbitrage_validated", "hold", "not_arbitrage", "liquidation", "lp_redemption"))
            self.assertEqual(int(i["gas"]["total_wei"]), int(i["gas"]["l2_wei"]) + int(i["gas"]["l1_wei"]))
            for t in i["transfers"] + i["swaps"]:
                for key in ("token", "token_in", "token_out"):
                    if key in t:
                        self.assertIn(t[key], d["tokens"])
        self.assertNotIn("generated_at", d)  # 다시 돌려도 바이트가 같도록 시각을 싣지 않는다

    def test_private_addresses_masked_when_data_exists(self):
        data = find_data()
        if data is None:
            self.skipTest("radius-data/review not available")
        private = ri.private_addresses(data)
        full = set(re.findall(r"0x[0-9a-f]{40}", self.text.lower()))
        self.assertFalse(full & private)
        self.assertNotIn(de.WETH, private)

    def test_offline_rebuild_is_identical_when_data_exists(self):
        data = find_data()
        if data is None:
            self.skipTest("radius-data/review not available")
        src = ri.ReviewSource([data / "answer_set" / "raw", data / "direct_evidence" / "cache"], data / "review" / "cache", offline=True)
        review, key, sheet, _ = ri.build(data, src, progress=lambda s: None)
        self.assertEqual(json.dumps(review, ensure_ascii=False, indent=1) + "\n", self.text)
        self.assertEqual(src.requests, 0)
        self.assertEqual([s["tx_hash"] for s in sheet], [i["tx"] for i in self.d["items"]])
        self.assertEqual(sum(x["preliminary_source"] == "adjudicated" for x in key), 4)


if __name__ == "__main__":
    unittest.main()
