"""operator_graph.py 오프라인 테스트: 네트워크 없이 합성 입력으로 간선·묶음 규칙·캐시·공개 범위를 확인한다."""
import io
import json
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path

import direct_evidence as de
import operator_graph as og

E1, E2, E3 = "0x" + "e1" * 20, "0x" + "e2" * 20, "0x" + "e3" * 20
C, X, F = "0x" + "cc" * 20, "0x" + "0a" * 20, "0x" + "f0" * 20
TOKEN = "0x" + "70" * 20


def tr(h, block, sender, to, category="external", value="0x1", asset=None, ts="2026-10-20T00:00:00.000Z", uid=None):
    return {"hash": h, "blockNum": hex(block), "uniqueId": uid or f"{h}:{category}:{sender}:{to}", "from": sender, "to": to,
            "category": category, "rawContract": {"value": value, "address": asset}, "metadata": {"blockTimestamp": ts}}


def view(address, calls, sends=None, hours=None):
    counted = sum(n for p, n in calls.items() if p != og.ZERO)
    top = max(calls, key=calls.get) if calls else None
    return dict(address=address, sends=sends or counted, counted_sends=counted, calls=calls, call_tx={p: ["0x" + "11" * 32] for p in calls},
                top_peer=top, top_share=round(calls[top] / counted, 4) if top else 0.0, funds={}, hours=hours or [1] + [0] * 23,
                tokens=[], rows=0, window=None, truncated=None, source=dict(file="f", sha256="ab" * 32))


def funding(funder, h="0x" + "22" * 32):
    return dict(funder=funder, tx_hash=h, block=10, timestamp="2026-01-01T00:00:00.000Z", value_wei="5",
                source=dict(cache="operator", method="alchemy_getAssetTransfers", response="responses/x.json", sha256="cd" * 32))


CODE = {"code": "0x6080" + "00" * 40, "source": dict(cache="operator", response="responses/c.json", sha256="ef" * 32)}


class ViewTest(unittest.TestCase):
    def test_calls_funds_and_self_transfer_dedup(self):
        raw = {"out": [tr("0x01", 1, E1, C, value="0x0"), tr("0x02", 2, E1, C, value="0x0"), tr("0x03", 3, E1, og.ZERO, value="0x0"),
                       tr("0x04", 4, E1, E2, value="0x5"), tr("0x05", 5, E1, E1, value="0x7", uid="self")],
               "in": [tr("0x05", 5, E1, E1, value="0x7", uid="self"), tr("0x06", 6, F, E1, category="erc20", value="0x9", asset=TOKEN)],
               "truncated": {"out": False, "in": False}}
        v = og.address_view(E1, raw)
        self.assertEqual(v["sends"], 5)                       # 서로 다른 송신 해시 (자기 자신 포함)
        self.assertEqual(v["calls"], {C: 2, og.ZERO: 1, E2: 1})
        self.assertEqual(v["counted_sends"], 3)               # 0 주소 제외
        self.assertEqual((v["top_peer"], v["top_share"]), (C, round(2 / 3, 4)))
        self.assertEqual(set(v["funds"]), {(E1, E2, "eth"), (F, E1, TOKEN)})  # 값 0·자기 자신 이동은 자금 간선 아님
        self.assertEqual(v["tokens"], [TOKEN])
        self.assertEqual(len(og.transfers(raw)), 6)           # uniqueId 가 같은 자기 송금은 한 번

    def test_repeat_contracts_threshold(self):
        self.assertEqual(og.repeat_contracts(view(E1, {C: 16, E2: 4})), [C])        # 20건 중 80%
        self.assertEqual(og.repeat_contracts(view(E1, {C: 15, E2: 5})), [])         # 75%
        self.assertEqual(og.repeat_contracts(view(E1, {C: 19})), [])                # 20건 미만

    def test_code_kind(self):
        self.assertEqual(og.code_kind("0x"), "eoa")
        self.assertEqual(og.code_kind("0xef0100" + "ab" * 20), "eoa")             # EIP-7702 위임
        self.assertEqual(og.code_kind("0x6080"), "contract")


class ClusterTest(unittest.TestCase):
    def build(self, owners=None, fund=None, codes=None, views=None, owner_eth=None):
        views = views or {E1: view(E1, {C: 30}), E2: view(E2, {C: 25}), E3: view(E3, {X: 1})}
        return og.build(views, {"random300": sorted(views)}, codes or {C: CODE}, owners or {}, fund or {}, owner_eth or {},
                        {}, {C}, set())

    def test_shared_contract_is_inferred_and_never_clusters(self):
        g, cl, groups = self.build()
        self.assertEqual(cl, [])
        shared = [e for e in g.edges if e["kind"] == "shared_contract"]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["level"], "inferred")
        self.assertEqual([x["kind"] for x in groups], ["shared_contract"])
        self.assertEqual(groups[0]["members"], [E1, E2])

    def test_owner_and_funded_by_owner(self):
        owners = {C: dict(owner=X, status="ok", block=1, source={})}
        fund = {E1: funding(X), E2: funding(F, "0x" + "33" * 32)}
        g, cl, groups = self.build(owners=owners, fund=fund, owner_eth={(X, E1): fund[E1], (X, E2): None})
        self.assertEqual(len(cl), 1)
        self.assertEqual(cl[0]["members"], sorted([C, E1, X]))   # E2 는 owner 에게서 ETH 를 받은 근거가 없어 빠짐
        self.assertEqual(cl[0]["rules"], ["K1_owner", "K3_funded_by_owner"])
        self.assertEqual(cl[0]["id"], "OP-001")
        used = {i for x in cl[0]["links"] for i in x["edges"]}
        self.assertTrue(all(e["level"] == "confirmed" for e in g.edges if e["id"] in used))
        # 첫 자금 거래와 같은 owner->EOA 이동은 중복 transfer 간선을 만들지 않음
        self.assertFalse([e for e in g.edges if e["kind"] == "transfer" and e["src"] == X])
        # 같은 첫 자금원이 아닌 두 주소는 same_funder 없음
        self.assertFalse([x for x in groups if x["kind"] == "same_funder"])

    def test_hardcoded_caller(self):
        code = dict(CODE, code="0x60" + E1[2:] + "00")         # 바이트 경계 (1바이트 뒤)
        g, cl, _ = self.build(codes={C: code})
        self.assertEqual([x["rules"] for x in cl], [["K2_hardcoded_caller"]])
        self.assertEqual(cl[0]["members"], sorted([C, E1]))
        odd = dict(CODE, code="0x6" + E1[2:] + "000")          # 반 바이트 어긋나면 아님
        _, cl2, _ = self.build(codes={C: odd})
        self.assertEqual(cl2, [])

    def test_same_funder_common_flag(self):
        views = {f"0x{i:040x}": view(f"0x{i:040x}", {C: 1}) for i in range(1, og.COMMON_FUNDER + 1)}
        fund = {a: funding(F, "0x" + f"{i:064x}") for i, a in enumerate(views)}
        _, groups = og.build(views, {"random300": sorted(views)}, {C: CODE}, {}, fund, {}, {}, set(), set())[1:]
        sf = [x for x in groups if x["kind"] == "same_funder"]
        self.assertEqual(len(sf), 1)
        self.assertTrue(sf[0]["common_funder"])
        self.assertEqual(len(sf[0]["members"]), og.COMMON_FUNDER)

    def test_hour_similarity(self):
        self.assertEqual(og.hour_similarity([1, 0] + [0] * 22, [2, 0] + [0] * 22), 1.0)
        self.assertEqual(og.hour_similarity([1, 0] + [0] * 22, [0, 1] + [0] * 22), 0.0)
        self.assertIsNone(og.hour_similarity([0] * 24, [1] * 24))

    def test_pool_edges_from_episodes(self):
        ep = dict(eoa=E1, contract=C, tx_hash="0x" + "44" * 32, receipt=dict(method="eth_getTransactionReceipt", response="responses/r.json"),
                  swaps=[dict(market="0x" + "b1" * 20, kind="uniswap_v2", token_in=TOKEN, token_out=de.WETH, log_index=1)], vault_swaps=[])
        g = og.build({E1: view(E1, {C: 30})}, {"random300": [E1]}, {C: CODE}, {}, {}, {}, {"random300": [ep]}, {C}, set())[0]
        use = [e for e in g.edges if e["kind"] == "uses_pool"]
        self.assertEqual((use[0]["src"], use[0]["count"]), (C, 1))   # 호출 컨트랙트가 거래 주체
        self.assertEqual(g.nodes["0x" + "b1" * 20]["kind"], "pool")
        self.assertEqual(len([e for e in g.edges if e["kind"] == "pool_token"]), 2)
        # 같은 거래가 두 결과(random300_v2, controls_v2)에 다 있으면 한 번만 센다
        dup = dict(ep, target_group="controls")
        g = og.build({E1: view(E1, {C: 30})}, {"random300": [E1]}, {C: CODE}, {}, {}, {},
                     {"random300": [ep], "controls": [dup]}, {C}, set())[0]
        self.assertEqual([e["count"] for e in g.edges if e["kind"] == "uses_pool"], [1])
        self.assertEqual([e["count"] for e in g.edges if e["kind"] == "pool_token"], [1, 1])


class SourceTest(unittest.TestCase):
    def test_chain_source_prefers_shared_cache_and_counts_new_requests(self):
        with tempfile.TemporaryDirectory() as d:
            shared, own = Path(d) / "shared", Path(d) / "own"
            body = lambda r: json.dumps(dict(jsonrpc="2.0", id=1, result="0x" + r["method"][-4:])).encode()
            de.Source(shared, transport=body).call("eth_getCode", [C, "0x1"])     # 기존 캐시 하나
            sent = []
            src = og.ChainSource([shared], own, transport=lambda r: sent.append(r) or body(r))
            self.assertEqual(src.call("eth_getCode", [C, "0x1"]), "0xCode")
            self.assertEqual(sent, [])                                            # 기존 캐시에서
            src.call("eth_getBalance", [C, "0x1"])
            self.assertEqual((len(sent), src.requests, dict(src.by_method)), (1, 1, {"eth_getBalance": 1}))
            ref = src.ref("eth_getBalance", [C, "0x1"])
            self.assertEqual(ref["cache"], "operator")
            self.assertEqual(len(ref["sha256"]), 64)
            self.assertEqual(og.ChainSource([shared], own, offline=True).call("eth_getBalance", [C, "0x1"]), "0xance")
            with self.assertRaises(RuntimeError):
                og.ChainSource([shared], own, offline=True).call("eth_getBalance", [E1, "0x1"])
            with self.assertRaises(ValueError):
                src.call("eth_getCode", [C, "latest"])                           # 움직이는 블록 태그 거부

    def test_read_owner(self):
        class Fake:
            def __init__(self, value=None, error=None):
                self.value, self.error = value, error

            def call(self, method, params):
                if self.error:
                    raise de.RPCError(method, self.error)
                return self.value

            def ref(self, method, params):
                return dict(method=method)
        word = "0x" + "0" * 24 + X[2:]
        self.assertEqual(og.read_owner(Fake(word), C, 1)[:2], (X, "ok"))
        self.assertEqual(og.read_owner(Fake("0x" + "0" * 64), C, 1)[:2], (None, "zero_owner"))
        self.assertEqual(og.read_owner(Fake("0x"), C, 1)[:2], (None, "not_an_address"))
        self.assertEqual(og.read_owner(Fake("0x" + "f" * 64), C, 1)[:2], (None, "not_an_address"))
        self.assertEqual(og.read_owner(Fake(error={"code": 3, "message": "execution reverted"}), C, 1)[:2],
                         (None, "reverted_or_error:3"))

    def test_throttled_transport_backoff_and_no_key_in_errors(self):
        sleeps, clock = [], iter(range(0, 1000)).__next__
        calls = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(req.full_url, 429, "rate", None, None)
            if len(calls) == 2:
                return Resp(json.dumps(dict(jsonrpc="2.0", id=1, error=dict(code=429))).encode())
            if len(calls) == 3:
                return Resp(json.dumps(dict(jsonrpc="2.0", id=1, result="0x1")).encode())
            raise urllib.error.HTTPError(req.full_url, 403, "forbidden", None, io.BytesIO(b"not allowed"))
        send = og.throttled_transport("SECRETKEY", sleep=sleeps.append, opener=opener, clock=lambda: 0.0)
        self.assertEqual(json.loads(send(dict(method="eth_getCode", params=[])))["result"], "0x1")
        self.assertEqual(send.state["retried"], 2)
        self.assertIn(1, sleeps)                  # 2^0
        self.assertIn(2, sleeps)                  # 2^1
        refused = send(dict(method="eth_getCode", params=[]))
        self.assertNotIn(b"SECRETKEY", refused)
        self.assertEqual(json.loads(refused)["error"]["code"], "http_403")

    def test_rate_limit_exhausted_raises_and_is_not_cached(self):
        def opener(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 429, "rate", None, None)
        sleeps = []
        send = og.throttled_transport("SECRETKEY", retries=4, sleep=sleeps.append, opener=opener, clock=lambda: 0.0)
        with tempfile.TemporaryDirectory() as d:
            src = og.ChainSource([], Path(d), transport=send)
            with self.assertRaises(RuntimeError) as ctx:
                src.call("eth_getCode", [C, "0x1"])
            self.assertNotIn("SECRETKEY", str(ctx.exception))
            self.assertEqual(list((Path(d) / "responses").iterdir()), [])      # 일시적 거절은 캐시에 남기지 않음
        self.assertEqual([x for x in sleeps if x >= 1], [1, 2, 4])             # 2^k 백오프

    def test_collect_history_pages_offline(self):
        def page(ts, key=None, n=1):
            return dict(transfers=[tr(f"0x{ts}{i}", 1, E1, C, ts=f"2026-10-{ts}T00:00:00.000Z") for i in range(n)], pageKey=key)

        class Fake:
            def __init__(self):
                self.seen = []

            def call(self, method, params):
                p = params[0]
                self.seen.append(p)
                if "fromAddress" in p:
                    return page("20" if not p.get("pageKey") else "10", "k1" if not p.get("pageKey") else None)
                return page("05")

            def ref(self, method, params):
                return dict(method=method)
        src = Fake()
        h = og.collect_history(src, E1, 100)
        self.assertEqual(h["pages"], {"out": 2, "in": 1})      # 송신이 더 짧게 끝나 한 페이지 더
        self.assertEqual(h["truncated"], {"out": False, "in": False})
        self.assertEqual(src.seen[0]["toBlock"], "0x64")
        self.assertEqual(src.seen[0]["category"], ["external", "erc20"])


class PublicTest(unittest.TestCase):
    def test_display_and_leak_check(self):
        private = {E1, C}
        self.assertEqual(og.display(E1, private, set()), E1[:6] + "…" + E1[-4:])
        self.assertEqual(og.display(E1, private, {E1}), E1)            # 무작위 300개는 그대로
        self.assertEqual(og.display(E2, private, set()), E2)
        og.leak_check(json.dumps({"a": og.mask(E1)}), private)
        for text in (E1, E1.upper().replace("0X", "0x"), E1[2:]):
            with self.assertRaises(ValueError):
                og.leak_check(json.dumps({"a": text}), private)

    def test_public_export_masks_private_edges(self):
        owners = {C: dict(owner=X, status="ok", block=1, source={})}
        fund = {E1: funding(X)}
        views = {E1: view(E1, {C: 30}), E2: view(E2, {C: 25, E1: 1})}
        sets = {"random300": [E2], "known_arb5": [E1], "controls_automation": [], "controls_human": [], "other_callers": []}
        g, cl, groups = og.build(views, sets, {C: CODE}, owners, fund, {(X, E1): fund[E1]}, {}, {C}, set())
        with self.assertRaises(ValueError):                             # 300개 주소도 사례 컨트랙트를 호출 -> 검토 필요
            og.public_export(og.full_result(dict(sets=sets, bot={C}, owners=owners, funding=fund), g, cl, groups, {}), {E1, C, X})
        views[E2] = view(E2, {E1: 25})                                  # 사례 컨트랙트를 호출하지 않으면 통과
        g, cl, groups = og.build(views, sets, {C: CODE}, owners, fund, {(X, E1): fund[E1]}, {}, {C}, set())
        full = og.full_result(dict(sets=sets, bot={C}, owners=owners, funding=fund), g, cl, groups, {})
        private = {E1, C, X}
        pub = og.public_export(full, private)
        text = json.dumps(pub, ensure_ascii=False)
        for a in private:
            self.assertNotIn(a[2:], text)
        self.assertIn(de.mask_hash("0x" + "22" * 32), text)             # 비공개 간선의 거래 해시는 가림
        self.assertEqual(pub["case"]["callers"][0]["id"], og.mask(E1))
        self.assertTrue(pub["case"]["callers"][0]["funder_is_owner"])
        self.assertEqual(pub["case"]["cluster"], "OP-001")

    def test_public_export_withholds_mixed_groups_and_hides_times(self):
        Y = "0x" + "a9" * 20
        views = {E1: view(E1, {C: 30}, hours=[1, 2] + [0] * 22), E2: view(E2, {X: 25}), E3: view(E3, {C: 40}, hours=[1, 2] + [0] * 22)}
        fund = {E1: dict(funding(Y), timestamp="2026-01-01T12:34:56.000Z"), E3: dict(funding(F), timestamp="2026-01-02T01:02:03.000Z"),
                E2: funding(Y)}
        sets = {"random300": [E2], "known_arb5": [E1, E3], "controls_automation": [], "controls_human": [], "other_callers": []}
        g, cl, groups = og.build(views, sets, {C: CODE}, {}, fund, {}, {}, {C}, set())
        full = og.full_result(dict(sets=sets, bot={C}, owners={}, funding=fund), g, cl, groups, {})
        pub = og.public_export(full, {E1, E3, C, Y, F})
        # 같은 자금원 Y 묶음 = 가린 E1 + 전체 주소 E2 -> 싣지 않음 (E2 의 자금원에서 E1 을 되찾을 수 있음).
        # 같은 컨트랙트 C 묶음 = 모두 가림 -> 싣는다
        self.assertEqual(pub["withheld"]["inferred"], {"same_funder": 1})
        self.assertEqual([(x["kind"], [m["id"] for m in x["members"]]) for x in pub["inferred"]],
                         [("shared_contract", [og.mask(E1), og.mask(E3)])])
        self.assertNotIn(E2[2:], json.dumps(pub))
        case = pub["case"]
        self.assertEqual({r["funded_on"] for r in case["callers"] if r["group"] == "known_arb5"}, {"2026-01-01", "2026-01-02"})
        self.assertNotRegex(json.dumps(case), r"T\d\d:\d\d")         # 초 단위 시각 -> 블록 -> 가린 주소 복원 방지
        self.assertEqual({r["first_funder"] for r in case["callers"]}, {"자금원 1", "자금원 2"})  # 자금원은 이름만
        self.assertNotIn(og.mask(Y), json.dumps(case, ensure_ascii=False))
        self.assertNotIn(og.mask(F), json.dumps(case, ensure_ascii=False))
        self.assertEqual([(x["kind"], x["withheld"]) for x in case["inferred"]], [("shared_contract", False), ("same_funder", True)])

    def test_case_marks_rows_in_shared_contract_group(self):
        # 사례 표의 송신 EOA 중 같은 컨트랙트 추정 묶음에 든 행만 표시 (송신 20건 미만·80% 미만은 묶음 밖)
        E4 = "0x" + "a8" * 20
        views = {E1: view(E1, {C: 30}), E3: view(E3, {C: 40}), E4: view(E4, {C: 5}), E2: view(E2, {X: 25})}
        sets = {"random300": [E2], "known_arb5": [E1, E3, E4], "controls_automation": [], "controls_human": [], "other_callers": []}
        g, cl, groups = og.build(views, sets, {C: CODE}, {}, {}, {}, {}, {C}, set())
        full = og.full_result(dict(sets=sets, bot={C}, owners={}, funding={}), g, cl, groups, {})
        case = og.public_export(full, {E1, E3, E4, C})["case"]
        self.assertEqual({r["id"]: r["in_shared"] for r in case["callers"]}, {og.mask(E1): True, og.mask(E3): True, og.mask(E4): False})
        self.assertEqual([x["size"] for x in case["inferred"] if x["kind"] == "shared_contract"], [2])

    def test_hour_baseline(self):
        day, night = [1] + [0] * 23, [0] * 23 + [1]
        views = {E1: view(E1, {C: 1}, hours=day), E2: view(E2, {C: 1}, hours=day), E3: view(E3, {C: 1}, hours=night),
                 X: view(X, {C: 1}, hours=[0] * 24)}                     # 송신 없는 주소는 빠짐
        b = og.hour_baseline(views, [E1, E2, E3, X], {E1: "a", E2: "a", E3: "b"})
        self.assertEqual(b["addresses"], 3)
        self.assertEqual(b["pairs"]["all"], dict(pairs=3, high=1, share=round(1 / 3, 4)))
        self.assertEqual(b["pairs"]["a"], dict(pairs=1, high=1, share=1.0))
        self.assertNotIn("b", b["pairs"])                                 # 같은 단계 쌍이 없음


class PublishedFilesTest(unittest.TestCase):
    """레포에 들어가는 화면 데이터(mockup-data/operator_graph.json, patterns.json)의 공개 범위 검사."""
    MASK = re.compile(r"0x[0-9a-fA-F]{4}…[0-9a-fA-F]{4}")
    FULL = re.compile(r"0x[0-9a-fA-F]{40}")

    def setUp(self):
        paths = [og.ROOT / "mockup-data" / f for f in ("operator_graph.json", "patterns.json")]
        if not all(p.exists() for p in paths):
            self.skipTest("화면 데이터 없음")
        self.og, self.pt = (json.loads(p.read_text()) for p in paths)

    def found(self, rx, obj):
        return set(rx.findall(json.dumps(obj, ensure_ascii=False)))

    def test_no_mixed_groups(self):
        for rec in self.og["clusters"] + self.og["inferred"]:
            self.assertFalse(self.found(self.MASK, rec) and self.found(self.FULL, rec), rec.get("id") or rec["kind"])

    def test_no_times_next_to_masked_addresses(self):
        self.assertNotRegex(json.dumps(self.og["case"]), r"T\d\d:\d\d")
        for k, r in self.pt["addresses"].items():
            if self.MASK.fullmatch(k):
                self.assertNotRegex(json.dumps(r), r"T\d\d:\d\d")
        for r in self.pt["others"]:
            self.assertNotRegex(json.dumps(r), r"T\d\d:\d\d")

    def test_hidden_masks_not_reachable_from_open_rows(self):
        """가린 사례(기업 제공 쪽)에만 나오는 가린 주소가 300개 주소 행의 상대로도 나오면, 그 300개 주소의 이력에서
        전체 주소를 찾을 수 있다. 대조군은 300개 안의 주소라 따로 본다(SPEC 공개 범위)."""
        hidden = self.found(self.MASK, self.og["case"])
        for rec in self.og["clusters"] + self.og["inferred"]:
            if not self.found(self.FULL, rec):
                hidden |= self.found(self.MASK, rec)
        hidden |= {r["id"] for r in self.pt["others"] if not r["group"].startswith("controls")}
        open_ctx = set()
        for k, r in self.pt["addresses"].items():
            if not self.MASK.fullmatch(k):
                open_ctx |= self.found(self.MASK, r)
        self.assertEqual(hidden & open_ctx, set())


class OntologyTest(unittest.TestCase):
    def test_ontology_matches_code(self):
        onto = json.loads((Path(__file__).resolve().parent / "ontology.json").read_text())
        self.assertEqual(set(onto["edge_kinds"]), set(og.EDGE_KINDS))
        for k, (level, _) in og.EDGE_KINDS.items():
            self.assertEqual(onto["edge_kinds"][k]["level"], level)
        self.assertEqual(set(onto["node_kinds"]), set(og.NODE_KINDS))
        self.assertEqual(onto["derived"]["operator_candidate"]["rules"].keys(), og.CLUSTER_RULES.keys())
        self.assertEqual(set(onto["verification_levels"]), {"confirmed", "inferred"})


if __name__ == "__main__":
    unittest.main()
