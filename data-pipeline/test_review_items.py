"""review_items: 네 층 고르기, 원문 해석(가짜 영수증), 토큰 정보, 가리기, 커밋된 mockup-data/review_items.json,
프로그램의 제안(suggestion, mockup-data/review_suggestions.json)."""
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
SUGGESTIONS = ROOT / "mockup-data" / "review_suggestions.json"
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


def synthetic(n_two=40, senders=30):
    """v2 결과 episode·순위·스왑 수를 흉내 낸 입력: 검증 통과 100, 해당 없음(스왑 2개 이상 n_two + 1개 60), 보류 80."""
    eps, swaps, ranking = [], {}, []
    sid = lambda i: "0x%040x" % (i % senders)
    add = lambda i, status: eps.append(dict(tx_hash="0x%064x" % i, eoa=sid(i), status=status))
    for i in range(100):
        add(i, "arbitrage_validated")
    for i in range(100, 100 + n_two + 60):
        add(i, "not_arbitrage")
        swaps["0x%064x" % i] = 2 if i < 100 + n_two else 1
    for i in range(300, 380):
        add(i, "hold")
    for r, i in enumerate(range(379, 299, -1), start=1):  # 해시가 큰 쪽이 순위 위
        ranking.append(dict(rank=r, tx_hash="0x%064x" % i, sender=sid(i), score=1 - r / 100))
    return eps, ranking, swaps


class ChooseTest(unittest.TestCase):
    def test_layer_counts_cap_overlap_and_order(self):
        eps, ranking, swaps = synthetic()
        picked, summary = ri.choose(eps, ranking, swaps, seed=1)
        self.assertEqual(Counter(p["layer"] for p in picked), Counter(validated=59, not_arbitrage=29, hold_top=15, hold_random=15))
        self.assertEqual(len(picked), ri.N)
        self.assertEqual(len({p["tx_hash"] for p in picked}), 118)  # 층 사이·층 안 겹침 없음
        for layer, _ in ri.LAYERS:
            per = Counter(p["sender"] for p in picked if p["layer"] == layer)
            if layer.startswith("hold"):  # 보류 두 층만 주소 제한 (검증 통과·해당 없음은 제한 없는 단순 무작위)
                self.assertLessEqual(max(per.values()), ri.PER_SENDER, layer)
            self.assertEqual(summary[layer]["senders"], len(per))
        status = {e["tx_hash"]: e["status"] for e in eps}
        want = dict(validated="arbitrage_validated", not_arbitrage="not_arbitrage", hold_top="hold", hold_random="hold")
        self.assertTrue(all(status[p["tx_hash"]] == want[p["layer"]] and p["verifier"] == want[p["layer"]] for p in picked))
        self.assertTrue(all(swaps[p["tx_hash"]] >= 2 for p in picked if p["layer"] == "not_arbitrage"))
        self.assertEqual(summary["not_arbitrage"]["pool_swaps_2plus"], 40)
        self.assertEqual(summary["not_arbitrage"]["picked_swaps_1"], 0)
        self.assertEqual(summary["validated"]["pool"], 100)

    def test_hold_top_follows_rank_and_skips_capped_senders(self):
        eps, ranking, swaps = synthetic(senders=2)  # 송신 주소 2개뿐이라 보류 층마다 최대 6건
        for e in eps:
            e["eoa"] = "0x%040x" % (int(e["tx_hash"], 16) % 2)
        for r in ranking:
            r["sender"] = "0x%040x" % (int(r["tx_hash"], 16) % 2)
        picked, summary = ri.choose(eps, ranking, swaps, seed=1)
        top = sorted((p for p in picked if p["layer"] == "hold_top"), key=lambda p: p["rank"])
        self.assertEqual(len(top), 6)  # 주소당 3건 x 2
        self.assertEqual([p["rank"] for p in top], [1, 2, 3, 4, 5, 6])  # 순위 순으로 내려가며 담는다 (홀짝 번갈아 3건씩)
        self.assertEqual(summary["hold_top"]["picked"], 6)
        self.assertEqual(summary["validated"]["picked"], 59)  # 제한 없음: 송신 주소 2개에서 59건

    def test_hold_random_avoids_hold_top(self):
        eps, ranking, swaps = synthetic()
        picked, _ = ri.choose(eps, ranking, swaps, seed=5)
        top = {p["tx_hash"] for p in picked if p["layer"] == "hold_top"}
        rnd = {p["tx_hash"] for p in picked if p["layer"] == "hold_random"}
        self.assertFalse(top & rnd)
        self.assertEqual(len(rnd), 15)

    def test_not_arbitrage_falls_back_to_one_swap_and_records_it(self):
        eps, ranking, swaps = synthetic(n_two=10)
        picked, summary = ri.choose(eps, ranking, swaps, seed=1)
        na = [p for p in picked if p["layer"] == "not_arbitrage"]
        self.assertEqual(len(na), 29)
        self.assertEqual((summary["not_arbitrage"]["picked_swaps_2plus"], summary["not_arbitrage"]["picked_swaps_1"]), (10, 19))
        self.assertEqual(sum(swaps[p["tx_hash"]] >= 2 for p in na), 10)

    def test_deterministic_and_independent_of_input_order(self):
        eps, ranking, swaps = synthetic()
        a, _ = ri.choose(eps, ranking, swaps, seed=1)
        b, _ = ri.choose(list(reversed(eps)), list(reversed(ranking)), swaps, seed=1)
        self.assertEqual(a, b)
        c, _ = ri.choose(eps, ranking, swaps, seed=2)
        self.assertNotEqual([p["tx_hash"] for p in a], [p["tx_hash"] for p in c])
        # 화면 순서는 층이 드러나지 않게 섞인다: 처음 10건이 한 층으로만 이뤄지지 않는다
        self.assertGreater(len({p["layer"] for p in a[:10]}), 1)


class PureTest(unittest.TestCase):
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
        self.assertEqual((it["notes"], it["offledger"]), ([], []))  # 토큰 이동과 스왑뿐인 거래: 설명할 다른 로그가 없다
        self.assertEqual(ri.token_meta(src, TOK1), {"symbol": "ONE", "decimals": 6})
        self.assertEqual(ri.token_meta(src, TOK2), {"symbol": None, "decimals": None})  # 읽지 못하면 원시 단위
        self.assertEqual(ri.token_meta(src, de.ZERO), {"symbol": "ETH", "decimals": 18})

    def test_notes_describe_other_logs(self):
        log = lambda i, addr, topics, data="0x": dict(logIndex=hex(i), address=addr, topics=topics, data=data)
        erc6909 = de.topic("Transfer(address,address,address,uint256,uint256)")
        logs = [log(1, TOK1, [TRANSFER, topic_addr(C), topic_addr(B)], "0x" + word(9_913_043)),
                log(2, C, [de.BRIDGED_WITHDRAWAL], "0x" + word(int(B, 16)) + word(int(TOK1, 16)) + word(9_913_043) + word(128) + word(0)),
                log(3, de.V4_POOL_MANAGER, [erc6909, topic_addr(de.ZERO), topic_addr(BOT), topic_addr(TOK1)], "0x" + word(int(BOT, 16)) + word(22_892)),
                log(4, C, [de.topic("BeforeExecution()")]), log(5, C, [de.topic("BeforeExecution()")]),
                log(6, BOT, ["0x" + "ab" * 32, topic_addr(TOK1)], "0x" + word(9_913_043)),
                log(7, C, [de.topic("BridgedWithdrawal(address,address,uint256,string)")],  # Transfer 금액과 다르다
                    "0x" + word(int(B, 16)) + word(int(TOK1, 16)) + word(5) + word(128) + word(0))]
        r = dict(logs=logs, to=BOT)
        meta = lambda t: {"symbol": "ONE", "decimals": 6} if t == TOK1 else None
        groups, off = ri.notes(r, de.classify_logs(logs), [], meta, ri.masker({BOT}))
        self.assertEqual([(g["kind"], g["name"], g["count"], g["i"]) for g in groups],
                         [("memo", "BridgedWithdrawal", 1, [2]), ("offledger", "Transfer (ERC-6909)", 1, [3]),
                          ("frame", "BeforeExecution", 2, [4, 5]), ("matched", None, 1, [6]), ("unknown", "BridgedWithdrawal", 1, [7])])
        self.assertEqual(groups[0]["texts"], [f"지급 기록 — ONE 9.91304 을 {B[:6]}…{B[-4:]} 에 보냄 (토큰 이동과 같은 금액)"])
        self.assertEqual(groups[1]["texts"], [f"ONE 0.02289 가 {BOT[:6]}…{BOT[-4:]} 몫의 맡겨 둔 잔고로 새로 생김 (토큰 이동 기록에는 없음)"])
        self.assertEqual(groups[2]["texts"], ["BeforeExecution — 묶음 실행 시작 표시"])
        self.assertEqual(groups[3]["texts"], ["이름 없는 기록 — 토큰 이동과 같은 금액 (ONE 9.91304)"])   # 값이 Transfer 금액과 같으면 matched
        self.assertEqual(groups[4]["texts"], ["BridgedWithdrawal — 무엇인지 확인 못 함"])             # 금액이 안 맞으면 이름과 확인 못 함만
        self.assertEqual(groups[3]["forms"], ["0x" + "ab" * 32])
        banned = ("Transfer", "ERC-6909", "topic", "0x0000", "0xabab")  # 문장에는 형식 번호·전문 용어·영(零) 주소를 쓰지 않는다
        self.assertFalse([t for g in groups if g["kind"] != "frame" for t in g["texts"] if any(x in t.replace("토큰 이동과", "") for x in banned)])
        self.assertEqual(off, [dict(i=3, standard="ERC-6909", emitter=de.V4_POOL_MANAGER, sender=de.ZERO, recipient=BOT[:6] + "…" + BOT[-4:],
                                    token=TOK1, id=str(int(TOK1, 16)), raw="22892", decimals=6)])  # 비공개 주소는 가린다

    def test_notes_for_storage_only_and_restating_logs(self):
        log = lambda i, addr, topics, data="0x": dict(logIndex=hex(i), address=addr, topics=topics, data=data)
        claim = lambda i, amount: log(i, de.V4_POOL_MANAGER, [de.ERC6909_TRANSFER, topic_addr(de.ZERO), topic_addr(C), topic_addr(TOK1)],
                                      "0x" + word(int(BOT, 16)) + word(amount))
        accrued = lambda i, toStakers: log(i, C, [de.FEE_ACCRUED, topic_addr(B), topic_addr(TOK1)],
                                           "0x" + word(100) + word(20) + word(30) + word(toStakers))
        logs = [log(1, POOL, [de.topic("GaugeSettled(uint256,uint256)")], "0x" + word(10**20) + word(5)),
                claim(2, 100), accrued(3, 50), accrued(4, 49)]   # 4: 나눈 몫의 합이 금액과 다르다
        groups, _ = ri.notes(dict(logs=logs, to=BOT), de.classify_logs(logs), [], lambda t: None, ri.masker({BOT}))
        self.assertEqual([(g["kind"], g["name"], g["i"]) for g in groups],
                         [("frame", "GaugeSettled", [1]), ("offledger", "Transfer (ERC-6909)", [2]), ("memo", "FeeAccrued", [3]),
                          ("unknown", "FeeAccrued", [4])])
        self.assertEqual([groups[0]["texts"], groups[2]["texts"], groups[3]["texts"]],
                         [["GaugeSettled — 게이지 보상 지수 갱신 (토큰 이동 없음)"],
                          ["FeeAccrued — 수수료 배분 기록 (맡겨 둔 잔고가 새로 생긴 금액과 같음)"], ["FeeAccrued — 무엇인지 확인 못 함"]])

    def test_unnamed_log_from_called_contract_is_memo(self):
        log = lambda i, addr: dict(logIndex=hex(i), address=addr, topics=["0x" + "cd" * 32], data="0x" + word(7))
        logs = [log(1, BOT), log(2, C)]  # 1: 거래가 호출한 컨트랙트가 남김, 2: 다른 컨트랙트
        groups, _ = ri.notes(dict(logs=logs, to=BOT.upper().replace("0X", "0x")), de.classify_logs(logs), [], lambda t: None, ri.masker(set()))
        self.assertEqual([(g["kind"], g["name"], g["i"], g["texts"]) for g in groups],
                         [("memo", None, [1], ["이름 없는 기록 — 이 거래가 호출한 컨트랙트가 남긴 자체 기록 (돈 이동 없음)"]),
                          ("unknown", None, [2], ["이름 없는 기록 — 무엇인지 확인 못 함"])])
        self.assertEqual([g.get("self_log") for g in groups], [True, None])  # 자체 기록으로 바꾼 묶음에만 표시 (제외 판단이 unknown 처럼 센다)

    def test_short_units_follows_screen_rule(self):
        # 화면의 rvShort 와 같은 자릿수: 정수부가 있으면 합쳐 6자리, 없으면 앞 0 뒤 4자리, 자르기
        for raw, dec, want in (("181031135513582634", 18, "0.181"), ("9913043", 6, "9.91304"), ("22892", 6, "0.02289"),
                               ("9900000000000", 18, "0.0000099"), ("1234567890", 6, "1,234.56"), ("0", 6, "0"), ("-85850530284716164", 18, "-0.08585")):
            self.assertEqual(ri.short_units(raw, dec), want, (raw, dec))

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
        self.assertEqual((d["version"], d["n"], len(d["items"]), d["seed"]), (ri.VERSION, ri.N + 3, ri.N + 3, ri.SEED))   # 기존 118건 + 추가 층에서 새로 더한 3건
        self.assertEqual((d["columns"], d["labels"], d["guide_version"]), (list(rl.COLUMNS), list(rl.LABELS), rl.GUIDE_VERSION))
        self.assertEqual([i["n"] for i in d["items"]], [f"R{j:02d}" for j in range(1, ri.N + 4)])
        self.assertEqual(len({i["tx"] for i in d["items"]}), ri.N + 3)
        self.assertEqual(len({i["id"] for i in d["items"]}), ri.N + 3)
        self.assertEqual([i["id"] for i in d["items"][ri.N:]], ["RV119", "RV120", "RV121"])   # 추가 층은 RV119 부터 이어 붙인다
        self.assertIn("13,251", d["sampling"]["population"])
        for i in d["items"]:
            self.assertRegex(i["tx"], r"^0x[0-9a-f]{64}$")
            self.assertRegex(i["id"], r"^RV\d{3}$")
            self.assertEqual(int(i["gas"]["total_wei"]), int(i["gas"]["l2_wei"]) + int(i["gas"]["l1_wei"]))
            for t in i["transfers"] + i["swaps"]:
                for key in ("token", "token_in", "token_out"):
                    if key in t:
                        self.assertIn(t[key], d["tokens"])
        self.assertNotIn("generated_at", d)  # 다시 돌려도 바이트가 같도록 시각을 싣지 않는다

    def test_screen_data_has_no_layer_status_or_score(self):
        banned = {"reveal", "preliminary", "layer", "group", "stratum", "strata", "verifier", "model_rank", "model_score",
                  "score", "rank", "hold_reasons", "sender_count"}
        keys = set()

        def walk(v):
            if isinstance(v, dict):
                keys.update(v)
                for k, x in v.items():
                    if k != "tokens":
                        walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(self.d)
        self.assertFalse(keys & banned, keys & banned)
        for word in ("arbitrage_validated", "hold_top", "hold_random", '"hold"'):
            self.assertNotIn(word, self.text)
        for i in self.d["items"]:
            self.assertEqual(set(i), {"n", "id", "tx", "block", "tx_index", "time", "status", "sender", "to", "value_wei", "method",
                                      "gas", "transfers", "swaps", "undecoded_swaps", "events", "sender_net", "notes", "offledger"} | ({"excluded"} & set(i)))
            for g in i["notes"]:
                self.assertIn(g["kind"], ("memo", "frame", "offledger", "liquidity", "lending", "flash", "liquidation", "matched", "unknown"))
                self.assertEqual((g["count"], len(set(g["i"]))), (len(g["i"]), len(g["i"])))
            for o in i["offledger"]:
                self.assertEqual(set(o), {"i", "standard", "emitter", "sender", "recipient", "token", "id", "raw", "decimals"})
            self.assertIn(i["status"], (0, 1))  # 거래 성공 여부 (검증기 상태가 아니다)

    def test_excluded_are_hold_with_unknown_notes(self):
        # 제외 표시: 제안이 보류이고 notes 에 unknown 줄이나 자체 기록(self_log)으로 바꾼 줄이 있는 항목만 (항목은 지우지 않는다)
        sg = json.loads(SUGGESTIONS.read_text(encoding="utf-8"))["items"]
        want = sorted(i["id"] for i in self.d["items"] if sg[i["tx"]]["status"] == "hold" and any(g["kind"] == "unknown" or g.get("self_log") for g in i["notes"]))
        self.assertEqual(sorted(i["id"] for i in self.d["items"] if i.get("excluded")), want)
        # 제안이 v3 로 바뀌며 RV020(보류 -> 통과)·RV032(보류 -> 해당 없음)는 제외에서 빠졌다 (v2 제안일 때 7건)
        self.assertEqual(want, ["RV006", "RV031", "RV074", "RV083", "RV118"])
        self.assertTrue(all(i["excluded"] is True for i in self.d["items"] if "excluded" in i))
        self.assertEqual(len(self.d["items"]), ri.N + 3)

    def test_new_layer_comes_from_newly_validated_and_is_deterministic(self):
        data = find_data()
        if data is None or not all((data / "direct_evidence" / run / "results.json").exists() for run in ("random300_v2", ri.NEW_LAYER_RUN)):
            self.skipTest("direct_evidence results not available")
        old = json.loads((data / "direct_evidence" / "random300_v2" / "results.json").read_text())["episodes"]
        new = json.loads((data / "direct_evidence" / ri.NEW_LAYER_RUN / "results.json").read_text())["episodes"]
        was = {e["tx_hash"].lower() for e in old if e["status"] == "arbitrage_validated"}
        pop = {e["tx_hash"].lower() for e in new if e["status"] == "arbitrage_validated"} - was
        have = [{"tx_hash": i["tx"]} for i in self.d["items"][:ri.N]]
        add, summary = ri.choose_new(old, new, have)
        self.assertEqual((summary["pool"], summary["picked"], summary["added"], summary["already_in_main"]), (ri.NEW_POOL, ri.NEW_QUOTA, 3, 1))
        self.assertEqual(len(pop), ri.NEW_POOL)
        self.assertTrue({c["tx_hash"] for c in add} <= pop and {c["tx_hash"] for c in add}.isdisjoint(c["tx_hash"] for c in have))
        self.assertEqual(add, ri.choose_new(list(reversed(old)), list(reversed(new)), have)[0])   # 결정적, 입력 순서와 무관
        self.assertEqual({i["tx"] for i in self.d["items"][ri.N:]}, {c["tx_hash"] for c in add})
        with self.assertRaises(RuntimeError):  # 모집단이 33이 아니면 멈춘다
            ri.choose_new(old, old, have)

    def test_key_when_data_exists(self):
        data = find_data()
        if data is None or not (data / "review" / "review_key.json").exists():
            self.skipTest("review_key.json not available")
        key = json.loads((data / "review" / "review_key.json").read_text())
        key = key[:ri.N]  # 레포 밖 키 파일은 기존 118건만 있을 수 있다 (추가 층은 다시 만들 때 붙는다). 기존 118건의 번호·해시는 그대로여야 한다
        self.assertEqual([k["n"] for k in key], [i["n"] for i in self.d["items"][:ri.N]])
        self.assertEqual([k["tx_hash"] for k in key], [i["tx"] for i in self.d["items"][:ri.N]])
        self.assertEqual(Counter(k["layer"] for k in key), Counter(validated=59, not_arbitrage=29, hold_top=15, hold_random=15))
        self.assertEqual(len({k["tx_hash"] for k in key}), ri.N)
        for layer in ("hold_top", "hold_random"):  # 주소 제한은 보류 두 층만
            self.assertLessEqual(max(Counter(k["sender"] for k in key if k["layer"] == layer).values()), ri.PER_SENDER)
        self.assertTrue(all(k["model_rank"] is not None for k in key if k["layer"] in ("hold_top", "hold_random")))
        self.assertTrue(all(k["model_rank"] is None for k in key if k["layer"] in ("validated", "not_arbitrage")))
        self.assertEqual({k["layer"]: k["verifier"] for k in key},
                         dict(validated="arbitrage_validated", not_arbitrage="not_arbitrage", hold_top="hold", hold_random="hold"))

    def test_private_addresses_masked_when_data_exists(self):
        data = find_data()
        if data is None:
            self.skipTest("radius-data/review not available")
        public = {l.strip().lower() for l in (data / "random300" / "addresses.txt").read_text().splitlines() if l.strip()}
        private = ri.private_addresses(data) - public  # the 300 random addresses are public, see build()
        full = set(re.findall(r"0x[0-9a-f]{40}", self.text.lower()))
        self.assertFalse(full & private)
        self.assertNotIn(de.WETH, private)

    def test_offline_rebuild_is_identical_when_data_exists(self):
        data = find_data()
        if data is None or not all((data / "direct_evidence" / run / "results.json").exists()
                                   for run in ("random300_v2", ri.NEW_LAYER_RUN, ri.SUGGEST_RUN)):
            self.skipTest("radius-data/review not available")
        src = ri.ReviewSource([data / "answer_set" / "raw", data / "direct_evidence" / "cache"], data / "review" / "cache", offline=True)
        review, key, sheet, _, suggestions = ri.build(data, src, progress=lambda s: None)
        self.assertEqual(json.dumps(review, ensure_ascii=False, indent=1) + "\n", self.text)
        self.assertEqual(json.dumps(suggestions, ensure_ascii=False, indent=1) + "\n", SUGGESTIONS.read_text(encoding="utf-8"))
        self.assertEqual(src.requests, 0)
        self.assertEqual([s["tx_hash"] for s in sheet], [i["tx"] for i in self.d["items"]])


def episode(status="arbitrage_validated", market=POOL2):
    """검증기 v2 에피소드 흉내: TOK1 -> (POOL) TOK2 -> (market) TOK1, 송신 주소 A·컨트랙트 BOT."""
    leg = lambda i, m, a, b, x, y: dict(log_index=i, kind="uniswap_v2", emitter=m, market=m, caller=BOT, recipient=BOT,
                                        token_in=a, token_out=b, amount_in=x, amount_out=y)
    gates = {g: dict(status="met", detail=f"subject {BOT} net", evidence=[]) for g in ri.GATES}
    e = dict(tx_hash=TX, eoa=A, contract=BOT, status=status, gates=gates, reasons=[], subject=dict(eoa=A, contract=BOT),
             gas=dict(fee_wei="210005", in_start_token="7.5"), net_token_deltas={TOK1: "100"}, net_asset_deltas={TOK1: "100"},
             net_profit_start_token="92.5", primary_cycle=dict(start_token=TOK1, legs=[leg(3, POOL, TOK1, TOK2, 1000, 50),
                                                                                     leg(6, market, TOK2, TOK1, "50", "1100")]))
    if status != "arbitrage_validated":
        gates["net_profit"]["status"] = "pending"
        e["reasons"] = ["net_profit:pending"]
    return e


class SuggestionTest(unittest.TestCase):
    def test_validated_has_cycle_money_and_no_sender(self):
        s = ri.suggestion(episode(), private={POOL2, A, BOT})
        self.assertEqual(set(s), {"status", "gates", "reasons", "cycle", "money"})
        self.assertEqual(s["status"], "arbitrage_validated")
        self.assertEqual([g["id"] for g in s["gates"]], list(ri.GATES))
        self.assertEqual({g["status"] for g in s["gates"]}, {"met"})
        self.assertEqual(s["cycle"]["start_token"], TOK1)
        self.assertEqual([(l["i"], l["market"], l["pool"], l["token_in"], l["raw_in"], l["token_out"], l["raw_out"]) for l in s["cycle"]["legs"]],
                         [(3, POOL, None, TOK1, "1000", TOK2, "50"), (6, POOL2[:6] + "…" + POOL2[-4:], None, TOK2, "50", TOK1, "1100")])
        v4 = ri.suggestion(episode(market=POOL2 + ":0x" + "7" * 64), private={POOL2})["cycle"]["legs"][1]  # V4: PoolManager:풀 id
        self.assertEqual((v4["market"], v4["pool"]), (POOL2[:6] + "…" + POOL2[-4:], "0x" + "7" * 64))
        self.assertEqual(s["money"], dict(gain_raw="100", gas_raw="8", net_raw="92", gas_wei="210005"))  # 반올림 (짝수 쪽)
        text = json.dumps(s)
        for a in (A, BOT, POOL2):   # 송신 주소·컨트랙트는 싣지 않고, 비공개 시장은 가린다
            self.assertNotIn(a, text)
        self.assertNotIn("detail", text)

    def test_hold_and_not_arbitrage_have_reasons_but_no_cycle(self):
        for status in ("hold", "not_arbitrage"):
            s = ri.suggestion(episode(status))
            self.assertEqual((s["status"], s["cycle"], s["money"], s["reasons"]), (status, None, None, ["net_profit:pending"]))
            self.assertEqual(next(g["status"] for g in s["gates"] if g["id"] == "net_profit"), "pending")

    def test_raw_int(self):
        self.assertEqual([ri.raw_int(v) for v in ("27190", 5, "1046.4645", "2.5", "-3.5", None)], ["27190", "5", "1046", "2", "-4", None])


class SuggestionsFileTest(unittest.TestCase):
    """mockup-data/review_suggestions.json: 118건 모두, 송신 주소·층·모델 값 없음, 다리 토큰은 review_items 의 tokens 에 있다."""
    def setUp(self):
        self.text = SUGGESTIONS.read_text(encoding="utf-8")
        self.d = json.loads(self.text)
        self.items = json.loads(ITEMS.read_text(encoding="utf-8"))

    def test_shape(self):
        d = self.d
        self.assertEqual(set(d), {"version", "verifier", "guide_version", "gates", "items", "source"})
        self.assertEqual((d["version"], d["verifier"], d["guide_version"], d["gates"]),
                         (ri.SUGGESTIONS_VERSION, "direct-evidence-v3", rl.GUIDE_VERSION, list(ri.GATES)))
        self.assertEqual(sorted(d["items"]), sorted(i["tx"] for i in self.items["items"]))
        # 제안은 지금 검증기(ri.SUGGEST_RUN, v3)의 결과다. 고를 때(v2)는 59/29/30 이었고, 이전 제안(random300_known_events)은
        # 65/34/22 였다. v3 에서 보류 11건이 통과 8·해당 없음 3 으로, 해당 없음 1건이 통과로 바뀌었다
        self.assertEqual(Counter(s["status"] for s in d["items"].values()), Counter(arbitrage_validated=74, not_arbitrage=36, hold=11))   # 추가 층 3건은 모두 통과
        self.assertNotIn("generated_at", d)
        for s in d["items"].values():
            self.assertEqual(set(s), {"status", "gates", "reasons", "cycle", "money"})
            self.assertEqual([g["id"] for g in s["gates"]], list(ri.GATES))
            valid = s["status"] == "arbitrage_validated"
            self.assertEqual(valid, all(g["status"] == "met" for g in s["gates"]))
            self.assertEqual((s["cycle"] is not None, s["money"] is not None), (valid, valid))
            self.assertEqual(bool(s["reasons"]), not valid)
            if valid:
                legs = s["cycle"]["legs"]
                self.assertEqual((legs[0]["token_in"], legs[-1]["token_out"]), (s["cycle"]["start_token"],) * 2)  # 출발 토큰으로 돌아온다
                self.assertTrue(all(a["token_out"] == b["token_in"] for a, b in zip(legs, legs[1:])))
                self.assertTrue(all(t in self.items["tokens"] for l in legs for t in (l["token_in"], l["token_out"])))
                self.assertGreater(int(s["money"]["net_raw"]), 0)

    def test_no_layer_score_or_sender(self):
        keys = set()

        def walk(v):
            if isinstance(v, dict):
                keys.update(v)
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(self.d)
        banned = {"layer", "group", "stratum", "model_rank", "model_score", "score", "rank", "sender", "eoa", "contract", "subject", "detail"}
        self.assertFalse(keys & banned, keys & banned)
        for word in ("hold_top", "hold_random"):
            self.assertNotIn(word, self.text)
        senders = {i["sender"] for i in self.items["items"]}  # 보낸 EOA 는 전체로도 가린 형태로도 싣지 않는다
        self.assertFalse(any(s in self.text for s in senders))

    def test_private_addresses_masked_when_data_exists(self):
        data = find_data()
        if data is None:
            self.skipTest("radius-data/review not available")
        public = {l.strip().lower() for l in (data / "random300" / "addresses.txt").read_text().splitlines() if l.strip()}
        private = ri.private_addresses(data) - public
        self.assertFalse(set(re.findall(r"0x[0-9a-f]{40}", self.text.lower())) & private)


if __name__ == "__main__":
    unittest.main()
